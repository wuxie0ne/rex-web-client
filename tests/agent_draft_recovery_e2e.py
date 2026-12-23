"""A missing ACP conversation can expose its own page-local draft for copying."""

import asyncio
import tempfile
from contextlib import AsyncExitStack
from pathlib import Path

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import ade_registry, host_at
from tests.agents_e2e import chat, start
from tests.hc_fixture import isolated_hc
from tests.isolated import workspace
from tests.task_agent_e2e import new_task, unsent
from tests.ui import browser_env, palette, pane_action, sign_in


async def exercise(pg, root, restart):
    await sign_in(pg, "en")
    await new_task(pg, "Check the build")
    await pg.select_option("#taskProgram", "acp:Echo")
    await pg.fill("#taskCwd", str(root))
    await pg.click("#taskSave")
    await unsent(pg, "Echo", "Check the build")
    old = await pg.evaluate("current")
    notes = "unsent page-local notes"
    pane = chat(pg)
    field = pane.locator("textarea")
    await field.fill(notes)
    await pane_action(pg, "Close view")
    await palette(pg, ">Reopen closed view")
    await expect(field).to_have_value(notes)
    await expect(field).to_be_editable()

    async def recovered():
        await expect(pane.locator(".agentMeta strong")).to_have_text(
            "This conversation was removed.", timeout=20000
        )
        assert await pg.evaluate("t => samePane(current, t)", old)
        await expect(field).to_have_value(notes)
        await expect(field).to_have_js_property("readOnly", True)
        await expect(pane.locator(".agentSend")).to_be_disabled()

    # Keep this browser, its task service and HC alive. A new execution host
    # has the same profile but no conversations from its predecessor.
    await restart()
    await recovered()
    await pane_action(pg, "Close view")
    await pg.locator("#undoNotices").get_by_role("button", name="Undo").last.click()
    await recovered()
    await pane_action(pg, "Close view")
    await palette(pg, ">Reopen closed view")
    await recovered()
    await pane_action(pg, "Close view")

    # A live namesake in the same directory must not inherit the old text.
    await start(pg, "Echo", root)
    fresh = await pg.evaluate("current")
    assert fresh["block_id"] != old["block_id"]
    await expect(field).to_have_value("")
    await field.fill("replacement draft")
    await pg.click("#tasksOpen")
    recover = pg.get_by_role("button", name="View local draft")
    await expect(pg.locator(".taskTerminal")).to_contain_text(old["block_id"][:8])
    await recover.press("Enter")
    await recovered()
    assert not await pg.evaluate("t => agents.hasDraft({...t, host:'other'})", old)
    async with await pg.context.browser.new_page() as peer:
        await sign_in(peer, "en")
        await peer.click("#tasksOpen")
        await expect(peer.locator(".taskTerminal")).to_have_attribute(
            "data-block", old["block_id"]
        )
        await expect(peer.locator(".taskAgentDraft")).to_have_count(0)
        assert not await peer.evaluate("t => agents.hasDraft(t)", old)
    await pg.locator(".agentRow").filter(has_text="Echo").click()
    await expect(field).to_have_value("replacement draft")
    assert await pg.evaluate("agents.info(current).turn === 0")

    # Ending leaves the transcript available. Explicit deletion on this
    # page discards its draft without touching the original owner's notes.
    end = pane.locator(".agentEnd")
    await end.click()
    await pg.locator(".confirmation .danger").click()
    await expect(end).to_have_text("Delete conversation")
    await pane_action(pg, "Close view")
    await palette(pg, ">Reopen closed view")
    await expect(end).to_have_text("Delete conversation")
    await expect(field).to_have_value("replacement draft")
    await end.click()
    await pg.locator(".confirmation .danger").click()
    await pg.wait_for_function("t => !agents.hasDraft(t) && !agents.info(t)", arg=fresh)
    assert await pg.evaluate("t => agents.hasDraft(t)", old)
    assert not await pg.evaluate(
        "s => [localStorage, sessionStorage].some(db => JSON.stringify(db).includes(s))",
        notes,
    )
    await pg.click("#machineOpen")
    async with pg.expect_navigation(wait_until="domcontentloaded"):
        await pg.click("#logout")
    await sign_in(pg, "en")
    await pg.click("#tasksOpen")
    await expect(pg.locator(".taskTerminal")).to_be_visible()
    await expect(recover).to_have_count(0)
    assert not await pg.evaluate("t => agents.hasDraft(t)", old)


async def run(root):
    errors = []
    async with isolated_hc() as hc, AsyncExitStack() as host:

        async def restart():
            await host.aclose()
            return await host.enter_async_context(host_at(root, hc))

        socket = await restart()
        async with (
            workspace(ade_registry(root, socket)),
            async_playwright() as p,
            await p.chromium.launch(env=browser_env()) as browser,
            await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
        ):
            pg.on("pageerror", errors.append)
            pg.set_default_timeout(6500)
            await exercise(pg, root, restart)
    assert not errors, errors


async def main():
    with tempfile.TemporaryDirectory(prefix="ade-draft-", dir="/tmp") as root:
        await run(Path(root))


if __name__ == "__main__":
    asyncio.run(main())
