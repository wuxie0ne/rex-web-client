"""Exercise an explicitly configured action on a private official Rex Server."""

import asyncio
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from machines import Machines
from rexapi import Rex, blocks
from tests.isolated import daemon, workspace
from tests.mixed_e2e import start
from tests.ui import browser_env, palette, pane_action, part, ready, sign_in

CONFIG = """
local function add()
  rex.session.new_window{
    layout = rex.layout.block{flavor = "com.superlogical.terminal.shell"}
  }
end
rex.action{name="scratch", title="Scratch", run=add}
rex.action{name="partial", title="Open then stop", run=function()
  add()
  error("discard this detail")
end}
rex.action{name="unlisted", title="Unlisted", run=add}
"""


async def count(rex, sid):
    view = await rex.call("session.view", session_id=sid)
    return len(list(blocks(view)))


async def exercise(pg, rex):
    await sign_in(pg, "en")
    first = await start(pg, "local")
    await pg.click("#splitX")
    second = await start(pg, "local")
    assert first != second
    await rex.call("session.attach_all", event_scope="session")
    await pg.keyboard.press("Alt+1")
    await ready(pg, first, False)
    await pg.evaluate("window.sourcePane = active; window.sourceStream = active.socket")
    dialog = pg.locator(".rexActionDialog")
    choose = dialog.locator("select")
    run = dialog.locator(".primary")
    status = dialog.locator("output")
    await palette(pg, ">Rex actions")
    await expect(choose).to_be_focused()
    await dialog.locator("summary").press("Enter")
    await expect(dialog.locator("details")).to_contain_text(first)
    await expect(dialog.locator("details")).to_contain_text(
        await pg.evaluate("current.block_id")
    )
    await expect(choose.locator("option")).to_have_count(3)
    await expect(choose).not_to_contain_text("Unlisted")
    await expect(run).to_be_disabled()
    await choose.select_option("scratch")
    await expect(dialog).to_contain_text("init.lua")
    await pg.keyboard.press("Escape")
    await expect(dialog).to_have_count(0)
    assert await count(rex, first) == 1

    await pane_action(pg, "Rex actions…")
    await choose.select_option("scratch")
    await run.press("Enter")
    await expect(status).to_have_text("The action returned.")
    await expect(run).to_be_disabled()
    await pg.keyboard.press("Escape")
    await expect(dialog).to_have_count(0)
    assert await count(rex, first) == 2 and await count(rex, second) == 1
    assert await pg.evaluate(
        "active === sourcePane && active.socket === sourceStream && panels.size === 2"
    )

    # An exception after the action changed the session is ambiguous.
    await pane_action(pg, "Rex actions…")
    await choose.select_option("partial")
    await run.click()
    await expect(status).to_contain_text("may have run in part")
    await expect(dialog).not_to_contain_text("discard this detail")
    await expect(choose).to_be_disabled()
    await expect(run).to_be_disabled()
    assert await count(rex, first) == 3 and await count(rex, second) == 1
    await pg.keyboard.press("Escape")

    # A lost browser response after the server accepts the action must
    # never result in a second submission.
    sent = []

    async def lose_reply(route):
        if route.request.post_data_json["op"] == "run":
            sent.append(route.request.post_data_json["name"])
            response = await route.fetch()
            assert response.ok
            await route.abort()
        else:
            await route.continue_()

    await pg.route("**/local/rex-actions", lose_reply)
    await palette(pg, ">Rex actions")
    await choose.select_option("scratch")
    await run.press("Enter")
    await expect(status).to_contain_text("may have run in part")
    await expect(run).to_be_disabled()
    await pg.keyboard.press("Escape")
    assert sent == ["scratch"] and await count(rex, first) == 4

    await pane_action(pg, "Rex actions…")
    await choose.select_option("scratch")
    # An idle lock can arrive while the chooser is open. The local switch
    # must invalidate this selection even with a writable connection.
    await pg.evaluate("terminalInput.set(false)")
    await ready(pg, first, True)
    await run.click()
    await expect(status).to_contain_text("Close and check again")
    await pg.keyboard.press("Escape")
    await pg.click("#terminalInputToggle")
    await ready(pg, first, False)
    await pg.evaluate("active.permission(false)")
    await ready(pg, first, True)
    await pane_action(pg, "Rex actions…")
    await expect(dialog).to_have_count(0)
    await expect(part(pg, "pasteStatus")).to_contain_text("Enable input")
    assert sent == ["scratch"] and await count(rex, first) == 4
    assert await count(rex, second) == 1


async def main():
    errors = []
    with tempfile.TemporaryDirectory(prefix="ade-actions-", dir="/tmp") as tmp:
        root = Path(tmp)
        (root / "init.lua").write_text(CONFIG)
        async with daemon(root) as sock:
            registry = Machines(
                {
                    "local_socket": sock,
                    "labels": {"local": "Rex demo"},
                    "rex_actions": {"local": ["scratch", "partial"]},
                },
                root / "machines.json",
            )
            async with (
                Rex(sock) as rex,
                workspace(registry),
                async_playwright() as p,
                await p.chromium.launch(env=browser_env()) as browser,
                await browser.new_page() as pg,
            ):
                pg.set_default_timeout(6500)
                pg.on("pageerror", errors.append)
                await exercise(pg, rex)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
