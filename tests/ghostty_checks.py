"""Default engine contract on a real ADE snapshot and a raw, disposable PTY."""

import asyncio
import re

from playwright.async_api import expect

from tests.ui import pane_action, part, ready, select_session, session_button, until

PROGRAM = r"""
import os, tty

tty.setraw(0)
os.write(1, ("\033]2;Ghostty probe\007\033[?2004h\033[?1h"
             "✅C\033[3GX\r\n⌘C\uf120\U000f04c5中文👩‍💻").encode())
with open("received", "wb", buffering=0) as capture:
    while data := os.read(0, 4096):
        capture.write(data)
"""


async def exercise(pg, first, second, base):
    capture = base / "received"
    async with asyncio.timeout(5):
        while not capture.exists():
            await asyncio.sleep(0.02)
    # A stale lazy import must not attach the abandoned pane or take its input.
    pending = asyncio.Event()
    resume = asyncio.Event()

    async def pause(route):
        pending.set()
        await resume.wait()
        await route.continue_()

    await pg.route(re.compile(r"/ghostty-engine\.js(?:\?|$)"), pause)
    await session_button(pg, second).click()
    try:
        await asyncio.wait_for(pending.wait(), 5)
        assert await pg.evaluate("!iconsLoading"), (
            "Icon font competes with engine startup"
        )
        await pg.evaluate("active.reset()")
        await session_button(pg, first).click()
    finally:
        resume.set()
    await ready(pg, first, False)
    await until(pg, "iconsReady")
    assert await pg.evaluate("""performance.getEntriesByType("resource")
        .filter(r => new URL(r.name).pathname === "/ghostty.wasm").length === 1""")
    await expect(pg.locator(".terminalGrid")).to_have_count(1)
    await expect(part(pg, "programTitle")).to_have_text("Ghostty probe")
    assert await pg.evaluate(r"""() => {
        const b=term.buffer.active, row=n=>b.getLine(b.baseY+n);
        return term.engine==="ghostty" && term.grid.querySelector("canvas") &&
          new TextDecoder().decode(term.snapshot().slice(0,8))==="GHOSTSNP" &&
          row(0).translateToString(true)==="✅X" &&
          row(0).getCell(0).getWidth()===2 &&
          row(1).translateToString(true)==="⌘C\uf120\u{f04c5}中文👩‍💻" &&
          [0,1,2,3].every(x=>row(1).getCell(x).getWidth()===1) &&
          term.modes.bracketedPasteMode && term.modes.applicationCursorKeysMode &&
          !performance.getEntriesByType("resource").some(r=>
            /\/(xterm[.\-]|addon-|paint\.js|decode\.js)/.test(r.name));
    }""")
    # The elected ADE renderer answers device queries separately from typed
    # input. Request one known cursor report, then type identical bytes.
    await pg.evaluate(r"""() => {
        term.focus();
        term.write(new TextEncoder().encode("\x1b[H\x1b[6n"));
        term.input("\x1b[1;1R");
        term.paste("一\r\n二");
    }""")
    await pg.keyboard.press("Control+v")
    await pg.keyboard.press("ArrowUp")
    if pg.context.browser.browser_type.name == "chromium":
        # The raw PTY must receive only the committed characters, once.
        cdp = await pg.context.new_cdp_session(pg)
        await cdp.send(
            "Input.imeSetComposition",
            {"text": "nihao", "selectionStart": 5, "selectionEnd": 5},
        )
        await expect(pg.locator(".ime-preedit")).to_have_text("nihao")
        await cdp.detach()
    await pg.keyboard.insert_text("你好")
    expected = "\x1b[1;1R\x1b[1;1R\x1b[200~一\r二\x1b[201~\x16\x1bOA你好".encode()
    # Place a surrogate pair across the first 8192-unit input chunk and
    # verify one pair of paste delimiters around the whole transfer.
    text = "a" * 8185 + "🚀中文" * 8192
    await pg.evaluate("text => term.paste(text)", text)
    expected += b"\x1b[200~" + text.encode() + b"\x1b[201~"
    async with asyncio.timeout(5):
        while capture.stat().st_size < len(expected):
            await asyncio.sleep(0.02)
    assert capture.read_bytes() == expected

    await pg.click("#machineOpen")
    await expect(pg.locator("#engine")).to_have_value("ghostty")
    await expect(pg.locator("#engineHint")).to_contain_text("Reconnect")
    await expect(pg.locator("#renderer")).to_be_hidden()
    await pg.select_option("#fontSize", "16")
    await pg.click("#machineClose")
    assert await pg.evaluate("term.options.fontSize===16")
    await pg.click("#terminalInputToggle")
    await pane_action(pg, "Reconnect")
    await ready(pg, first, True)
    await pg.evaluate(r"""() => {
        term.input("no");
        term.paste("no");
        term.write("\x1b[H\x1b[6n");
    }""")
    expected += b"\x1b[1;1R"
    async with asyncio.timeout(5):
        while capture.stat().st_size < len(expected):
            await asyncio.sleep(0.02)
    await pg.click("#terminalInputToggle")
    await ready(pg, first, False)
    await pg.keyboard.press("Enter")
    async with asyncio.timeout(5):
        while capture.stat().st_size <= len(expected):
            await asyncio.sleep(0.02)
    assert capture.read_bytes() == expected + b"\r"
    await pg.click("#splitX")
    await select_session(pg, second)
    await expect(pg.locator("article[data-engine=ghostty]")).to_have_count(2)
    await pg.keyboard.type("other")
    await until(
        pg, "term.buffer.active.getLine(0)?.translateToString(true).includes('other')"
    )
    # Teardown must close search and release its selection while its buffer
    # still exists. The original pane stays connected.
    await pg.keyboard.press("Control+Shift+f")
    query = pg.locator("article.focused .terminalFind input")
    await expect(query).to_be_focused()
    await query.fill("other")
    await until(pg, "term.getSelection()==='other'")
    await pg.evaluate("active.reset()")
    await expect(query).to_be_hidden()
    await expect(pg.locator(".terminalGrid")).to_have_count(1)
    assert capture.read_bytes() == expected + b"\r"
    print("Ghostty snapshot, graphemes, input origin, reconnect and split isolation OK")

    # A failed Ghostty load must still mount the host VT redraw on this socket.
    await pg.route("**/ghostty.wasm*", lambda route: route.abort())
    await pg.reload()
    await session_button(pg, second).click()
    await ready(pg, second, False)
    await until(pg, "term.engine === 'xterm'")
    await until(
        pg, "term.buffer.active.getLine(0)?.translateToString(true).includes('other')"
    )
    await pg.keyboard.type("fallback")
    await until(
        pg,
        "term.buffer.active.getLine(0)?.translateToString(true).includes('fallback')",
    )
    assert capture.read_bytes() == expected + b"\r"
    print("xterm fallback restores ADE VT and sends input only to its own pane")
