"""Closing a split returns the keyboard to its opener or its nearest sibling."""

import asyncio

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.ade_host_e2e import command
from tests.arrange_e2e import drag
from tests.git_fixture import repository
from tests.ui import (
    browser_env,
    observe_current,
    pane_action,
    ready,
    sign_in,
    tab_buttons,
)


async def exercise(pg, cwd):
    async def shell(label, split=None):
        target = await pg.evaluate(
            "options => createSession('studio', options)",
            {"label": label, "cwd": str(cwd), "split": split},
        )
        await ready(pg, target["session_id"], False)
        return target["session_id"]

    await asyncio.to_thread(repository, cwd)
    await sign_in(pg, "en")
    server = await shell("server")
    await command(pg, "role=server")
    tests = await shell("tests", "horizontal")
    await command(pg, "role=tests")
    await pg.evaluate("window.testStream = active.socket")
    await pane_action(pg, "Open file tree in pane")
    item = pg.get_by_role("treeitem", name="app.py", exact=True)
    await item.press("Space")
    await expect(pg.locator(".quickLook")).to_be_visible()
    await pg.keyboard.press("Escape")
    await expect(item).to_be_focused()
    await pane_action(pg, "Close view")
    await ready(pg, tests, False)

    # No explicit refocus. Check which shell actually gets the first input.
    await pg.keyboard.type('printf %s "$role" > received')
    await pg.keyboard.press("Enter")
    marker = cwd / "received"
    async with asyncio.timeout(4):
        while not marker.exists() or not marker.read_text():
            await asyncio.sleep(0.02)
    assert marker.read_text() == "tests"

    # The preview occupies a separate tab here. Back in the split, move the
    # original read-only requester away from the Git pane before closing it.
    await observe_current(pg)
    await ready(pg, tests, True)
    await pane_action(pg, "Open Git changes in pane")
    await pg.locator(".resourceEntry").filter(has_text="app.py").click()
    await pg.get_by_role("button", name="Preview in pane").click()
    await expect(tab_buttons(pg)).to_have_count(2)
    await pane_action(pg, "Close view")
    await expect(pg.locator("article.focused .resourcePatch")).to_be_visible()
    panes = pg.locator("#terminalPanel article")
    await drag(pg, panes.nth(1).locator(".paneTitle"), panes.first, "Swap panes")
    await pg.keyboard.press("Alt+3")
    await pane_action(pg, "Close view")
    await ready(pg, tests, True)
    assert await pg.evaluate("active.socket === testStream")

    # A background removal must leave the tree focused. Its opener has now
    # gone, so prefer the adjacent terminal in this branch over the far left.
    await pg.keyboard.press("Alt+2")
    await ready(pg, server, False)
    await pane_action(pg, "Open file tree in pane")
    tree = pg.locator("article.focused [role=tree]")
    await expect(tree).to_be_visible()
    await pg.keyboard.press("Alt+2")
    await ready(pg, server, False)
    lint = await shell("lint", "vertical")
    await pg.keyboard.press("Alt+4")
    await expect(tree).to_be_visible()
    await pg.evaluate(
        "id => closePane([...panels].find(p => p.target?.session_id === id))", server
    )
    await expect(tree).to_be_focused()
    await pane_action(pg, "Close view")
    await ready(pg, lint, False)
    await shell("logs", "vertical")
    await pane_action(pg, "Hide and keep running")
    await ready(pg, lint, False)
    assert await pg.evaluate(
        "[...panels].every(p => p.term.options.disableStdin === (p.socket === testStream))"
    )


async def main():
    errors = []
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        web_ade({}) as (root, _),
        await browser.new_page(viewport={"width": 1280, "height": 800}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(6000)
        await exercise(pg, root / "sample")
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
