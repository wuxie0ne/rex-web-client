"""Check an uncertain ACP send without replaying it or losing newer edits."""

import asyncio

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import echo_profiles, web_ade
from tests.ade_targets_e2e import delayed
from tests.agents_e2e import AGENTS, chat, send, start
from tests.fixed_review_e2e import turns
from tests.task_agent_e2e import new_task, unsent
from tests.ui import browser_env, sign_in


async def launch(pg, root, name, goal):
    await new_task(pg, goal)
    await pg.fill("#taskTitle", name + " task")
    await pg.select_option("#taskProgram", "acp:" + name)
    await pg.fill("#taskCwd", str(root))
    await pg.click("#taskSave")
    await unsent(pg, name, goal)


async def exercise(pg, root):
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    await sign_in(pg, "en")
    await start(pg, "Reviewer", root)
    await launch(pg, root, "Planner", "permission")
    pane = chat(pg)
    field = pane.locator(".agentInput")
    mode = pane.locator(".agentMode")
    notice = pane.locator(".agentDelivery")
    check = pane.get_by_role("button", name="Check delivery")
    planner = pg.locator(".agentRow").filter(has_text="Planner")
    writer = pg.locator(".agentRow").filter(has_text="Writer")
    await mode.select_option("grant")
    peer = pane.locator(".agentChoose")
    await peer.select_option(label=f"Reviewer · {root}")
    reviewer = await peer.input_value()

    # The host accepts both actions. Lose each prompt's first receipt lookup
    # as well, but let the permission reply recover on its automatic lookup.
    requests = []
    lost = set()

    def record(request):
        if request.method == "POST" and request.url.endswith("/api/ade/studio/agents"):
            requests.append(request.post_data_json)

    async def interrupt(route):
        body = route.request.post_data_json
        if body["action"] in ("prompt", "lookup_prompt", "reply"):
            key = (body["action"], body["key"])
            if key not in lost:
                lost.add(key)
                assert (await route.fetch()).ok
                return await route.abort()
        await route.continue_()

    pg.on("request", record)
    await pg.route(AGENTS, interrupt)
    await field.press("Enter")
    await expect(notice).to_contain_text("Delivery unconfirmed")
    await pane.get_by_role("button", name="Allow once").click()
    await expect(pane.locator("[data-kind=agent]")).to_have_text("Allowed")
    await expect(field).to_be_editable()
    await expect(notice).to_contain_text("Delivery unconfirmed")

    await launch(pg, root, "Writer", "Unsent next task")
    await expect(notice).to_be_hidden()
    await planner.click()
    await expect(field).to_have_value("permission")
    await expect(peer).to_have_value("")
    await expect(notice).to_contain_text("Delivery unconfirmed")
    await field.press("Enter")
    await expect(field).to_have_value("permission")
    await expect(notice).to_contain_text("Delivery unconfirmed")
    await check.press("Enter")
    await expect(notice).to_be_hidden()
    await expect(field).to_have_value("")
    await expect(mode).to_have_value("prompt")
    assert await turns(host) == {"Planner": 1, "Reviewer": 0, "Writer": 0}
    prompt, lookup, reply, answer, manual = requests
    assert prompt["action"] == "prompt" and reply["action"] == "reply"
    assert prompt["target"] == reviewer and prompt["target_turn"] == 0
    assert lookup == manual == dict(prompt, action="lookup_prompt")
    assert answer == dict(reply, action="lookup_reply")

    # Editing back to identical text creates a new draft. Even a successful
    # check of the old send must preserve it and leave the active task alone.
    requests.clear()
    await send(pg, "Continue")
    await expect(notice).to_contain_text("Delivery unconfirmed")
    await expect(pane.locator("[data-kind=agent]").last).to_have_text("Echo: Continue")
    await expect(pane.locator(".agentSend")).to_be_disabled()
    await field.press("Enter")
    await expect(field).to_have_value("Continue")
    await field.fill("Edited follow-up")
    await field.fill("Continue")
    async with delayed(pg, AGENTS) as held:
        await check.press("Enter")
        await asyncio.wait_for(held.wait(), 5)
        await writer.click()
        await expect(field).to_have_value("Unsent next task")
    await expect(field).to_have_value("Unsent next task")
    await planner.click()
    await expect(notice).to_be_hidden()
    await expect(field).to_have_value("Continue")
    await expect(pane.locator(".agentSend")).to_be_enabled()
    prompt, lookup, manual = requests
    assert lookup == manual == dict(prompt, action="lookup_prompt")
    assert await turns(host) == {"Planner": 2, "Reviewer": 0, "Writer": 0}
    await pg.unroute(AGENTS, interrupt)
    pg.remove_listener("request", record)


async def missing_receipts(pg):
    # This time neither write reaches the host. An absent receipt still
    # needs a human check before allowing another message or decision.
    actions = []

    async def disappear(route):
        if route.request.method == "POST":
            kind = route.request.post_data_json["action"]
            actions.append(kind)
            if kind in ("reply", "prompt"):
                return await route.abort()
        await route.continue_()

    pane = chat(pg)
    notice = pane.locator(".agentDelivery")
    clear = notice.get_by_role("button", name="I’ve checked")
    await pg.route(AGENTS, disappear)
    await send(pg, "Uncertain test")
    await notice.get_by_role("button", name="Check delivery").click()
    await expect(notice).to_contain_text("No receipt found")
    await notice.locator("summary").click()
    await expect(notice.locator("pre")).to_have_text("Uncertain test")
    await clear.click()
    await expect(pane.locator("textarea")).to_have_value("Uncertain test")
    assert actions == ["prompt", "lookup_prompt", "lookup_prompt"]
    await pg.unroute(AGENTS, disappear)

    await send(pg, "permission")
    allow = pane.get_by_role("button", name="Allow once")
    await expect(allow).to_be_enabled()
    await pg.route(AGENTS, disappear)
    await allow.click()
    await expect(notice).to_contain_text("Delivery unconfirmed")
    await expect(allow).to_be_disabled()
    await clear.click()
    await expect(allow).to_be_enabled()
    assert actions[3:] == ["reply", "lookup_reply"]
    await pg.unroute(AGENTS, disappear)
    await pane.get_by_role("button", name="Deny", exact=True).click()
    await expect(pane.locator("[data-kind=agent]").last).to_have_text("Rejected")


async def main():
    errors = []
    profiles = dict.fromkeys(("Echo", "Planner", "Writer"), echo_profiles()["Echo"])
    async with (
        web_ade(profiles) as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(7500)
        await exercise(pg, root)
        await missing_receipts(pg)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
