"""Desktop task review must leave a sibling TUI's input and grid alone."""

import asyncio
import sys
import uuid

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.git_fixture import repository
from tests.ui import (
    browser_env,
    palette,
    pane_action,
    ready,
    select_session,
    sign_in,
)

TUI = r"""
import os, signal, tty
tty.setraw(0)

def resized(*_):
    with open("../grids", "a") as grid:
        grid.write("%d,%d\n" % os.get_terminal_size(0))

signal.signal(signal.SIGWINCH, resized)
resized()
os.write(1, b"\x1b[?1049hReview fixture")
while data := os.read(0, 4096):
    with open("../input", "ab") as keys:
        keys.write(b"." * len(data))
"""


async def inspector(pg, work):
    await pg.locator("#contextReview").press("Enter")
    await expect(pg.locator("#changesList [data-file='app.py']")).to_be_visible()
    # Navigation schedules a later focus() that must not steal the next key.
    await pg.evaluate(
        """() => new Promise(done =>
            requestAnimationFrame(() => requestAnimationFrame(() => done())))"""
    )
    await pg.keyboard.press("ArrowDown")
    await expect(pg.locator("#filesDialog :focus")).to_have_count(1)
    await pg.locator("#inspectorClose").press("Enter")
    await expect(pg.locator(".terminalInput")).to_be_focused()
    await pg.keyboard.press("x")
    async with asyncio.timeout(5):
        while not (work / "input").exists() or not (work / "input").stat().st_size:
            await asyncio.sleep(0.01)
    assert (work / "input").stat().st_size == 1


async def pending_paste(pg):
    # A pending paste makes the terminal non-reusable for other sessions.
    # It must still accept focus changes without a reconnect or a late send.
    assert await pg.evaluate("""() => {
        const clipboardData = new DataTransfer();
        const file = new File(["."], "sample.png", {type: "image/png"});
        file.arrayBuffer = () => new Promise(done => {
            window.finishRead = () => done(new ArrayBuffer(1));
        });
        clipboardData.items.add(file);
        term.textarea.dispatchEvent(new ClipboardEvent("paste", {
            clipboardData, bubbles: true, cancelable: true
        }));
        return active.busy() && !!window.finishRead;
    }""")


async def split(pg, work, sid):
    await pane_action(pg, "Open Git changes in pane")
    await pg.locator(".resourceList button").filter(has_text="app.py").click()
    await expect(pg.locator(".resourcePatch")).to_be_visible()
    peer = pg.locator("#taskContext .taskPeer")
    await expect(peer).to_contain_text("Review fixture")
    await expect(pg.locator("#taskContext button:visible")).to_have_count(1)
    strip = pg.locator("#taskContext")
    height = await strip.evaluate("el => el.offsetHeight")
    # Allow the initial split's 100 ms debounced fit to reach the real TUI.
    await pg.wait_for_timeout(250)
    grids = (work / "grids").read_text()
    await peer.press("Enter")
    await ready(pg, sid, False)
    await expect(pg.locator(".terminalInput")).to_be_focused()
    await expect(pg.locator("#contextGoal")).to_be_visible()
    assert await strip.evaluate("el => el.offsetHeight") == height
    await pg.wait_for_timeout(200)
    await pending_paste(pg)
    await pg.keyboard.press("Alt+Backquote")
    await expect(pg.locator(".resourceArea")).to_be_focused()
    await pg.keyboard.press("ArrowDown")
    await pg.keyboard.press("Alt+Backquote")
    await expect(pg.locator(".terminalInput")).to_be_focused()
    await palette(pg, ">Previous pane")
    await expect(pg.locator(".resourceArea")).to_be_focused()
    await expect(pg.locator(".resourcePatch")).to_be_visible()
    await palette(pg, "Review fixture")
    await expect(pg.locator(".terminalInput")).to_be_focused()
    # Leaving the pane cancels the pending read even if focus returns before
    # the clipboard promise resolves.
    assert await pg.evaluate("!active.busy() && !term.options.disableStdin")
    await pg.keyboard.press("Alt+Backquote")
    await expect(pg.locator(".resourceArea")).to_be_focused()
    await pg.evaluate("finishRead()")
    await pg.keyboard.press("Alt+1")
    await ready(pg, sid, False)
    await pg.wait_for_timeout(200)
    assert (work / "grids").read_text() == grids
    assert (work / "input").stat().st_size == 1

    await pending_paste(pg)
    await pg.click("#terminalInputToggle")
    await ready(pg, sid, True)
    await pg.evaluate("finishRead()")
    await pg.keyboard.press("Alt+2")
    await peer.click()
    await ready(pg, sid, True)
    await pg.keyboard.press("Alt+Backquote")
    await expect(pg.locator(".resourceArea")).to_be_focused()
    await pane_action(pg, "Close view")
    await ready(pg, sid, True)
    await pg.keyboard.press("Alt+Backquote")
    await ready(pg, sid, True)
    assert await pg.evaluate("panels.size === 1 && terminalTabs.length === 1")
    assert (work / "input").stat().st_size == 1


async def main():
    errors = []
    events = []

    def observe(ws):
        if "/terminal?" in ws.url:
            events.append("connect")
            ws.on(
                "framesent",
                lambda frame: (
                    events.append("image") if isinstance(frame, bytes) else None
                ),
            )

    async with (
        web_ade(profiles={}) as (work, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        root = work / "project"
        await asyncio.to_thread(repository, root)
        endpoint = Endpoint.from_config({"socket": str(work / "host.sock")})
        terminal = await endpoint.request(
            "terminals",
            {
                "action": "create",
                "key": str(uuid.uuid4()),
                "cwd": str(root),
                "argv": [sys.executable, "-I", "-c", TUI],
            },
        )
        sid = "term:" + terminal["id"]
        pg.on("pageerror", errors.append)
        pg.on("websocket", observe)
        pg.set_default_timeout(6500)
        await sign_in(pg, "en")
        await select_session(pg, sid, host="studio")
        await expect(pg.locator("#taskContext")).to_be_hidden()
        await pane_action(pg, "Link to a new task")
        await pg.fill("#taskTitle", "Review fixture")
        await pg.fill("#taskGoal", "Keep this goal unsent")
        await pg.click("#taskSave")
        await pg.locator(".taskTerminal .primary").first.click()
        await ready(pg, sid, False)
        await inspector(pg, work)
        await split(pg, work, sid)
        assert events == ["connect"]
    assert not errors, errors
    print("Task review focus, terminal input and grid isolation OK")


if __name__ == "__main__":
    asyncio.run(main())
