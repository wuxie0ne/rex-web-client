"""Answer one ACP request without leaving an inline review or its split."""

import asyncio

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.agents_e2e import AGENTS, chat, send, start
from tests.git_fixture import repository
from tests.inspector_e2e import activity, modules
from tests.terminal_journey_e2e import launch, split_grid
from tests.ui import browser_env, select_session, sign_in, until


async def exercise(pg, peer, root):
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    repo = root / "project"
    await asyncio.to_thread(repository, repo)
    paths = (repo / "api", repo / "ui")
    sessions = [await launch(host, path) for path in paths]
    for path in paths:
        (path / "go").touch()
    await asyncio.to_thread(modules, repo, paths)
    await sign_in(pg, "en")
    await start(pg, "Planner", root)
    await chat(pg).locator("textarea").fill("Keep my draft")
    await until(pg, "sessionStorage.rexPendingRevision == null")
    await sign_in(peer, "en")
    await expect(chat(peer).locator(".agentMeta strong")).to_have_text("Idle")
    await select_session(pg, sessions[0], host="studio")
    await pg.click("#splitX")
    await select_session(pg, sessions[1], host="studio")
    await split_grid(pg, paths)
    await pg.click("#filesButton")
    await pg.click("#inspectorTabs [data-tab=changes]")
    await pg.click("#changesList [data-file='ui/app.py']")
    row = pg.locator("#diffLines .diffLine.add").first
    await row.hover()
    await row.locator(".diffCommentBtn").click()
    field = pg.locator(".diffCommentForm input[type=text]")
    await field.fill("Review this line")
    await field.evaluate("el => el.setSelectionRange(7, 11)")
    await until(pg, "sessionStorage.rexPendingRevision == null")
    before = activity(paths)
    requests = []

    def record(req):
        if req.method == "POST" and req.url.endswith("/api/workspaces"):
            requests.append({"action": "layout"})
        if req.method == "POST" and req.url.endswith("/api/ade/studio/agents"):
            requests.append(req.post_data_json)

    pg.on("request", record)
    peek = pg.locator(".attentionWrap .permissionPeek")
    dialog = pg.locator(".agentPermission")
    allow = dialog.get_by_role("button", name="Allow once")
    await send(peer, "permission")
    await expect(peek).to_be_visible()
    await expect(field).to_be_focused()
    await peek.click()
    await expect(dialog.locator("header button")).to_be_focused()
    await expect(dialog.locator(".agentScope")).to_contain_text("Studio · " + str(root))
    await expect(dialog).to_contain_text("./example.txt")
    await allow.focus()
    # A second client answers first, then presents a different proposal.
    await chat(peer).get_by_role("button", name="Deny").click()
    await send(peer, "permission child")
    await expect(allow).to_be_disabled()
    await pg.keyboard.press("Enter")
    await expect(dialog).to_be_visible()
    await expect(dialog).not_to_contain_text("./child.txt")
    await pg.keyboard.press("Escape")
    await expect(field).to_be_focused()
    assert not requests

    # The host receives the answer but the first receipt read is also lost.
    async def lose_ack(route):
        assert (await route.fetch()).ok
        await route.abort()

    await pg.route(AGENTS, lose_ack)
    await peek.click()
    await expect(dialog.locator(".agentChild")).to_contain_text("Reviewer")
    await expect(dialog).to_contain_text("./child.txt")
    await allow.press("Enter")
    await expect(dialog).to_contain_text("Delivery unconfirmed")
    await expect(allow).to_be_disabled()
    await pg.unroute(AGENTS, lose_ack)
    await dialog.get_by_role("button", name="Check delivery").click()
    await expect(dialog).to_contain_text("Host accepted this permission reply")
    await pg.keyboard.press("Escape")
    await expect(field).to_be_focused()
    await pg.keyboard.press("x")
    await expect(field).to_have_value("Review x line")
    reply, check, manual = requests
    assert reply["action"] == "reply" and reply["child"] and reply["option"] == "yes"
    assert check == manual == dict(reply, action="lookup_reply")
    assert activity(paths) == before

    await send(peer, "permission large")
    await pg.click("#inboxOpen")
    await pg.locator(".taskPending .permissionPeek").press("Enter")
    await expect(dialog).to_contain_text("Write file")
    await expect(allow).to_have_count(0)
    await dialog.get_by_role("button", name="Deny").press("Enter")
    await expect(dialog).to_contain_text("Host accepted this permission reply")
    await pg.keyboard.press("Escape")
    await expect(pg.locator("#taskBoard")).to_be_visible()
    assert len(requests) == 4 and requests[-1]["option"] == "no"
    # Another uncertain reply must survive closing the dialog, even when
    # the host has already marked the permission resolved. Only this browser
    # lost the receipt, so the second client has nothing to investigate.
    await send(peer, "permission")
    await pg.locator(".taskPending .permissionPeek").press("Enter")
    await pg.route(AGENTS, lose_ack)
    await dialog.get_by_role("button", name="Deny").press("Enter")
    await expect(dialog).to_contain_text("Delivery unconfirmed")
    await pg.keyboard.press("Escape")
    await pg.unroute(AGENTS, lose_ack)
    task = pg.locator(".taskPending").filter(has_text="Planner")
    await expect(task).to_contain_text("Delivery unconfirmed")
    await expect(peek).to_have_count(0)
    await expect(peer.locator(".attentionRow")).to_have_count(0)
    await task.get_by_role("button", name="View unconfirmed delivery").click()
    await expect(chat(pg).locator(".deliveryNotice summary")).to_be_focused()
    await chat(pg).get_by_role("button", name="Check delivery").press("Enter")
    await expect(pg.locator(".attentionRow")).to_have_count(0)
    replies = [r for r in requests[4:] if r["action"] != "layout"]
    reply, check, manual = replies
    assert reply["option"] == "no" and manual == check == dict(
        reply, action="lookup_reply"
    )
    await expect(chat(pg).locator("textarea")).to_have_value("Keep my draft")


async def main():
    errors = []
    async with (
        web_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
        await browser.new_page() as peer,
    ):
        for page in (pg, peer):
            page.on("pageerror", errors.append)
            page.set_default_timeout(6500)
        await exercise(pg, peer, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
