"""A second client changes the recipient of an already edited report quote."""

import asyncio
from uuid import uuid4

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import paired_ade
from tests.agents_e2e import chat
from tests.report_handoff_e2e import BUILD_AGENTS, offline, setup
from tests.ui import browser_env, until


async def advance(pg, remote, sender, turn):
    await remote.request(
        "agents",
        {
            "action": "prompt",
            "id": sender,
            "turn": turn,
            "text": "Another client",
            "key": str(uuid4()),
        },
    )
    await until(
        pg,
        f"agents.info(current)?.turn === {turn + 1} && agents.info(current)?.state === 'idle'",
    )


async def exercise(pg, root):
    await setup(pg, root)
    await pg.locator('.agentRow[title^="Reviewer · Echo · Build"]').click()
    mode = chat(pg).locator(".agentMode")
    await mode.select_option("prompt")
    await pg.locator(".agentRow").filter(has_text="Lead").click()
    await chat(pg).locator(".agentQuote").click()
    dialog = pg.locator(".agentHandoff")
    await dialog.locator("select").select_option(label="Build · Reviewer · Echo")
    await dialog.locator("textarea").fill("Short excerpt")
    await dialog.get_by_role("button", name="Append to draft").click()
    await dialog.get_by_role("button", name="Open draft").click()
    await expect(dialog).to_have_count(0)
    field = chat(pg).locator(".agentInput")
    await expect(field).to_be_editable()
    text = await field.input_value() + "\nEdited here <img src=x>"
    await field.fill(text)
    sender = await pg.evaluate("current.block_id")
    remote = Endpoint.from_config({"socket": str(root / "right" / "host.sock")})
    writes = []

    def record(request):
        if request.method == "POST" and request.url.endswith("/agents"):
            writes.append(request.post_data_json)

    pg.on("request", record)
    chip = chat(pg).locator(".quoteSource")
    await expect(chip).to_contain_text("Studio · Reviewer")
    preview = pg.locator(".quoteReview")
    confirm = preview.get_by_role("button", name="Confirm and send")
    await mode.select_option("grant")
    await chat(pg).locator(".agentChoose").select_option(label=f"Unrelated · {root}")
    await field.press("Enter")
    await expect(preview.locator(".quoteRecipient")).to_contain_text("Unrelated")
    await expect(preview).to_contain_text("delivery mode changed")
    await pg.keyboard.press("Escape")
    await expect(field).to_be_focused()
    await mode.select_option("prompt")
    assert not writes

    await advance(pg, remote, sender, 0)
    await expect(chip).to_contain_text("Review before sending")
    await field.press("Enter")
    await expect(preview).to_contain_text("Turn 0")
    await expect(preview.locator(".quoteRecipient")).to_contain_text("Turn 1")
    await expect(preview.locator("pre")).to_have_text(text, use_inner_text=False)
    await expect(preview.locator("img")).to_have_count(0)
    await expect(preview.get_by_role("button", name="Back to editing")).to_be_focused()
    await expect(confirm).to_be_enabled()
    await advance(pg, remote, sender, 1)
    await expect(confirm).to_be_disabled()
    await pg.keyboard.press("Escape")
    await expect(field).to_have_value(text)
    assert not writes

    await pg.route(BUILD_AGENTS, offline)
    await until(pg, "agentStore.hosts.get('build').online === false")
    await pg.unroute(BUILD_AGENTS, offline)
    await until(pg, "agentStore.hosts.get('build').online")
    await field.press("Enter")
    await expect(preview).to_contain_text("host reconnected")
    await expect(preview.locator(".quoteRecipient")).to_contain_text("Turn 2")
    assert not writes
    await confirm.click()
    await expect(field).to_have_value("")
    await expect(chip).to_be_hidden()
    await until(
        pg, "agents.info(current)?.turn === 3 && agents.info(current)?.state === 'idle'"
    )
    [request] = writes
    assert request.pop("key")
    assert request == {"action": "prompt", "id": sender, "turn": 2, "text": text}
    assert await pg.evaluate("""() => [localStorage, sessionStorage].every(s =>
      !JSON.stringify(s).includes("Short excerpt"))""")


async def main():
    errors = []
    async with (
        paired_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.set_default_timeout(7000)
        pg.on("pageerror", errors.append)
        await exercise(pg, root)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
