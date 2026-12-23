"""Keep a real full-screen application intact across paste, moves and reconnect."""

import asyncio
import json
import sys
import uuid

from playwright.async_api import async_playwright, expect

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.arrange_e2e import drag
from tests.ui import (
    browser_env,
    draft,
    pane_action,
    part,
    ready,
    select_session,
    sign_in,
    tab_buttons,
    until,
)

# Set application cursor keys and bracketed paste once. A viewer reconnect
# must restore both modes without requiring the running program to redraw.
TUI = r"""
import os, signal, time, tty
tty.setraw(0)
def resized(*_):
    with open("sizes", "a") as grid:
        grid.write("%d,%d\n" % os.get_terminal_size(0))
signal.signal(signal.SIGWINCH, resized)
resized()
os.write(1, b"\x1b[?1049h\x1b[?2004h\x1b[?1hWaiting")
while not os.path.exists("go"):
    time.sleep(0.005)
while data := os.read(0, 4096):
    with open("keys", "ab") as keys:
        keys.write(data)
"""

# The six-byte bracketed-paste prefix puts the emoji across the browser's
# first 8192-code-unit boundary. A broken surrogate pair changes the PTY bytes.
TEXT = ("审阅 the change 卷· " * 900)[:8185] + "🧭" + "最后的修改 á." * 75


async def launch(host, path, label=None):
    path.mkdir()
    terminal = await host.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "cwd": str(path),
            **({"label": label} if label else {}),
            "argv": [sys.executable, "-I", "-c", TUI],
        },
    )
    return "term:" + terminal["id"]


async def received(path, expected):
    keys = path / "keys"
    async with asyncio.timeout(5):
        while not keys.exists() or keys.stat().st_size < len(expected):
            await asyncio.sleep(0.01)
    assert keys.read_bytes() == expected, "PTY input changed, repeated or reordered"


async def pty_grid(path, cols, rows):
    async with asyncio.timeout(4):
        while not (path / "sizes").read_text().endswith(f"{cols},{rows}\n"):
            await asyncio.sleep(0.01)


async def split_grid(pg, paths):
    await until(
        pg,
        """count => panels.size === count && [...panels].every(p => {
        const t = p.term, dims = t?.proposeDimensions();
        return p.owner === "self" && t?.engine === "ghostty" && dims &&
            t.cols === dims.cols && t.rows === dims.rows &&
            t.modes.bracketedPasteMode && t.buffer.active.type === "alternate";
    })""",
        len(paths),
    )
    grids = await pg.evaluate("[...panels].map(p => [p.term.cols, p.term.rows])")
    for path, grid in zip(paths, grids, strict=True):
        await pty_grid(path, *grid)
    return grids


async def draft_focus(pg):
    panes = pg.locator("#terminalPanel article")
    await part(pg, "draftOpen").click()
    text = draft(pg).locator("textarea")
    await text.fill("draft")
    await text.evaluate("el => el.setSelectionRange(1, 3)")
    await panes.last.locator("[data-part=screen]").click(position={"x": 100, "y": 90})
    await expect(panes.last.locator(".terminalInput")).to_be_focused()
    await pg.keyboard.press("Alt+Backquote")
    await expect(text).to_be_focused()
    await pg.keyboard.press("Enter")
    await expect(text).to_have_value("d\nft")

    await drag(pg, panes.first.locator(".paneTitle"), panes.last, "Swap panes")
    await expect(text).to_be_focused()
    await pg.keyboard.press("x")
    await expect(text).to_have_value("d\nxft")
    # Both the outer margin and the canvas target the PTY. A subsequent
    # move must preserve that choice while the draft stays visible.
    await part(pg, "viewport").click(position={"x": 100, "y": 1})
    await expect(panes.last.locator(".terminalInput")).to_be_focused()
    await text.click()
    await part(pg, "screen").click(position={"x": 100, "y": 90})
    await expect(panes.last.locator(".terminalInput")).to_be_focused()
    await drag(pg, panes.last.locator(".paneTitle"), panes.first, "Swap panes")
    await expect(panes.first.locator(".terminalInput")).to_be_focused()
    await expect(text).to_have_value("d\nxft")


async def nested_zoom(pg, host, paths):
    editor, monitor = paths
    logs = editor.parent / "logs"
    sid = await launch(host, logs)
    (logs / "go").touch()
    await pg.click("#splitY")
    await select_session(pg, sid, host="studio")
    await pg.keyboard.press("Alt+1")
    # Make the editor the smaller child on both axes.
    for axis, x, y in (("horizontal", 0.3, 0.5), ("vertical", 0.5, 0.3)):
        split = pg.locator(f".split.{axis}")
        box = await split.bounding_box()
        await split.locator(":scope > .divider").hover()
        await pg.mouse.down()
        await pg.mouse.move(box["x"] + x * box["width"], box["y"] + y * box["height"])
        await pg.mouse.up()
    paths = editor, logs, monitor
    original = await split_grid(pg, paths)
    assert original[0][0] < original[2][0] and original[0][1] < original[1][1]
    await pg.keyboard.press("Alt+z")
    pane = pg.locator("article.focused")
    assert (
        await pane.bounding_box() == await pg.locator("#terminalPanel").bounding_box()
    )
    full = await pg.evaluate("term.proposeDimensions()")
    await until(pg, "({cols, rows}) => term.cols === cols && term.rows === rows", full)
    await pty_grid(editor, full["cols"], full["rows"])
    await pg.click("#zoom")
    assert await split_grid(pg, paths) == original
    await expect(pane.locator(".terminalInput")).to_be_focused()


async def exercise(pg, work):
    host = Endpoint.from_config({"socket": str(work / "host.sock")})
    editor, monitor = paths = (work / "editor", work / "monitor")
    first, second = await launch(host, editor), await launch(host, monitor)
    (monitor / "go").touch()
    frames = []

    def sent(data):
        if isinstance(data, str) and (message := json.loads(data))["type"] == "input":
            frames.append(len(message["data"].encode()))

    pg.on(
        "websocket",
        lambda ws: ws.on("framesent", sent) if "/terminal?" in ws.url else None,
    )
    await sign_in(pg, "en")
    await pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await select_session(pg, first, host="studio")
    await pg.click("#splitX")
    await select_session(pg, second, host="studio")
    await pg.keyboard.press("Alt+1")
    await ready(pg, first, False)
    original = await split_grid(pg, paths)
    await expect(pg.locator("article.focused .terminalInput")).to_be_focused()

    # Hold the PTY reader until after the move so the paste is still in flight.
    await pg.evaluate("text => navigator.clipboard.writeText(text)", TEXT)
    await pg.keyboard.press("Control+Shift+v")
    await pg.keyboard.press("ArrowUp")
    await pane_action(pg, "Move to new tab")
    (editor / "go").touch()
    await expect(tab_buttons(pg)).to_have_count(2)
    expected = b"\x1b[200~" + TEXT.encode() + b"\x1b[201~\x1bOA"
    await received(editor, expected)
    assert len(frames) >= 3 and sum(frames) == len(expected) and frames[-1] == 3
    await until(pg, "cols => term.cols > cols", original[0][0])
    await pg.keyboard.press("m")
    await pg.keyboard.press("Alt+PageUp")
    await ready(pg, second, False)
    await until(pg, "cols => term.cols > cols", original[1][0])
    await pg.keyboard.press("b")
    await received(monitor, b"b")
    await pg.keyboard.press("Alt+PageDown")
    await ready(pg, first, False)
    await pg.keyboard.press("ArrowDown")
    expected += b"m\x1bOB"
    await received(editor, expected)
    await pane_action(pg, "Move pane…")
    await pg.get_by_role("button", name="Split left", exact=True).click()
    await expect(tab_buttons(pg)).to_have_count(1)
    assert await split_grid(pg, paths) == original
    await draft_focus(pg)
    await pg.keyboard.press("k")
    expected += b"k"
    await received(editor, expected)
    await draft(pg).locator("header button").click()
    assert await split_grid(pg, paths) == original
    sizes = [(path / "sizes").read_text() for path in paths]
    await pg.evaluate("window.editor = active")
    await pg.keyboard.press("Alt+2")
    await ready(pg, second, False)
    await pg.evaluate("""() => {
        window.monitorStream = active.socket;
        window.oldStream = editor.socket;
        oldStream.close();
    }""")
    await until(pg, "editor.socket !== oldStream && editor.reusable()")
    assert await pg.evaluate("""editor.term.options.disableStdin && editor.owner === "free" &&
        active.socket === monitorStream && active.owner === "self" &&
        document.activeElement === active.term.textarea""")
    await pg.keyboard.press("c")
    await received(monitor, b"bc")
    await pg.keyboard.press("Alt+1")
    await ready(pg, first, True)
    await expect(draft(pg)).to_have_count(0)
    assert await pg.evaluate("active.draft.read().value") == "d\nxft"
    assert await pg.evaluate("[term.cols, term.rows]") == original[0]
    await pg.keyboard.press("x")
    await pg.keyboard.press("Control+Shift+Enter")
    await ready(pg, first, False)
    await pg.keyboard.press("ArrowRight")
    # Include the 100 ms debounced auto-fit following an input grant.
    await pg.wait_for_timeout(200)
    await received(editor, expected + b"\x1bOC")
    await received(monitor, b"bc")
    assert await pg.evaluate(
        'term.modes.bracketedPasteMode && term.buffer.active.type === "alternate"'
    )
    assert [(path / "sizes").read_text() for path in paths] == sizes
    await nested_zoom(pg, host, paths)


async def main():
    errors = []
    async with (
        web_ade(profiles={}) as (work, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        pg.on("pageerror", errors.append)
        pg.set_default_timeout(7500)
        await exercise(pg, work)
    assert not errors, errors
    print("Multi-frame paste, moves, draft focus, read-only reconnect and PTY grids OK")


if __name__ == "__main__":
    asyncio.run(main())
