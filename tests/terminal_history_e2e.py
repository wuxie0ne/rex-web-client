"""Navigate real Ghostty scrollback and verify which keys reach a private PTY."""

import asyncio
import sys
import uuid

from playwright.async_api import async_playwright, expect

from tests.ade_fixture import web_ade
from tests.host_client import HostClient
from tests.ui import browser_env, palette, part, ready, select_session, sign_in, until

PROGRAM = r"""
import os, tty

tty.setraw(0)
def emit(data):
    os.write(1, data)

def block(number):
    emit(f"提示-{number} ".encode() + b"\x1b]133;B\x07\r\n\x1b]133;C\x07")
    emit(b"output\r\n" * 120 + b"\x1b]133;D;0\x07")

emit(b"READY")
while key := os.read(0, 1):
    with open("keys", "ab") as capture:
        capture.write(key)
    if key == b"s":
        # A cancellation and an unrelated OSC must not advertise prompts.
        emit(b"\x1b]133;A\x18\x1b]2;133;A\x07" + b"plain\r\n" * 100)
        emit(b"SPLIT\r\n\x1b]13")
    if key == b"p":
        emit(b"3;A;aid=test\x1b\\")
        block(1)
    if key == b"m":
        for i in (2, 3):
            emit(b"\x1b]133;A\x07")
            block(i)
        emit(b"FINISHED")
    if key == b"a":
        emit(b"\x1b[?1049h\x1b[?1hALT")
    if key == b"q":
        emit(b"\x1b[?1l\x1b[?1049l")
"""


async def exercise(pg, root):
    host = HostClient(root / "host.sock")
    row = await host.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "argv": [sys.executable, "-I", "-c", PROGRAM],
            "cwd": str(root),
        },
    )
    sid, keys = "term:" + row["id"], root / "keys"
    await sign_in(pg, "en", direct_keys=True)
    await select_session(pg, sid, host="studio")
    await until(pg, 'active.owner === "self"')
    await pg.evaluate("""() => {
        window.inView = text => {
            const buffer = term.buffer.active;
            return Array.from({length: term.rows}, (_, i) =>
              buffer.getLine(buffer.viewportY + i)?.translateToString(true))
              .some(line => line?.includes(text));
        };
        active.focus();
    }""")
    await until(pg, "inView('READY')")
    bar = pg.locator("article.focused .terminalFind")
    query, status = bar.locator("input"), bar.locator("output")
    press = pg.keyboard.press
    # No split exists. A bound but unavailable action must not leak to the PTY.
    await press("Alt+z")
    await press("s")
    await until(pg, "inView('SPLIT')")
    await press("Control+Shift+f")
    await expect(bar.get_by_role("button", name="Previous match")).to_be_disabled()
    await expect(status).to_be_empty()
    await press("Escape")
    await press("p")
    await until(pg, "term.canJumpToPrompt && term.buffer.active.baseY > 150")
    await press("m")
    await until(pg, "inView('FINISHED')")
    await press("Control+Shift+Period")
    await pg.fill("#quickQuery", ">Search command history")
    await press("Enter")
    await expect(pg.locator("#quickQuery")).to_have_value("%")
    await until(pg, "inView('FINISHED')")
    await pg.fill("#quickQuery", "%output")
    await expect(pg.locator("#quickResults [role=option]")).to_have_count(0)
    await expect(pg.locator("#quickEmpty")).to_be_visible()
    await pg.fill("#quickQuery", "%提示-1")
    await expect(pg.locator("#quickResults [role=option]")).to_have_count(1)
    await press("Enter")
    await until(pg, "inView('提示-1')")
    assert keys.read_bytes() == b"spm"
    await pg.evaluate("term.scrollToBottom()")
    await until(pg, "inView('FINISHED')")
    await press("Control+Shift+f")
    await expect(query).to_be_focused()
    await expect(status).to_have_text("Jump to prompt")
    await press("ArrowUp")
    await until(pg, "inView('提示-3')")
    await bar.get_by_role("button", name="Previous prompt").click()
    await expect(query).to_be_focused()
    await until(pg, "inView('提示-2')")
    await press("ArrowDown")
    await until(pg, "inView('提示-3')")
    await press("Escape")
    await palette(pg, ">Previous prompt")
    await until(pg, "inView('提示-2')")

    await press("Control+Shift+f")
    await query.fill("提示")

    async def match(index):
        await expect(status).to_have_text(f"{index} / 3")
        await until(
            pg, "i => term.getSelection()==='提示' && inView('提示-' + i)", index
        )

    await match(1)
    await press("Enter")
    await match(2)
    await press("F3")
    await match(3)
    await bar.get_by_role("button", name="Next match").click()
    await match(1)
    await press("Shift+Enter")
    await match(3)
    await press("Shift+F3")
    await match(2)
    await query.fill("never-matches")
    await expect(status).to_have_text("No matches")
    await query.fill("")
    await expect(status).to_have_text("Jump to prompt")
    assert keys.read_bytes() == b"spm"

    # Enter a TUI while the find field owns focus. Native controls and
    # cursor keys must still reach the process after the screen switch.
    await pg.evaluate("term.input('a')")
    await expect(bar).to_be_hidden()
    await expect(pg.locator(".terminalInput")).to_be_focused()
    await press("Control+f")
    await press("Control+v")
    await press("ArrowUp")
    await press("Control+Shift+f")
    await expect(bar.get_by_role("button", name="Previous match")).to_be_disabled()
    await press("Escape")
    await press("q")
    await until(pg, "term.buffer.active.type==='normal'")
    expected = b"spma\x06\x16\x1bOAq"
    assert keys.read_bytes() == expected

    await pg.click("#machineOpen")
    await pg.click("#shortcutHelp summary")
    await pg.check("#shortcutPass")
    await pg.click("#machineClose")
    await expect(pg.locator(".terminalInput")).to_be_focused()
    await press("Alt+z")
    await press("a")
    await until(pg, "term.buffer.active.type==='alternate'")
    await press("q")
    await until(pg, "term.buffer.active.type==='normal'")
    expected += b"\x1bzaq"
    assert keys.read_bytes() == expected

    await pg.click("#terminalInputToggle")
    await ready(pg, sid, True)
    await pg.click("#machineOpen")
    await pg.select_option("#language", "zh-CN")
    await pg.click("#machineClose")
    await part(pg, "historyOpen").click()
    await expect(status).to_have_text("跳至提示符")
    await bar.get_by_role("button", name="上一个提示符").click()
    await query.fill("提示")
    await match(1)
    await query.fill("never-matches")
    await expect(status).to_have_text("没有匹配项")
    await press("Escape")
    assert await pg.evaluate("term.options.disableStdin && !term.hasSelection()")
    # The pinned core repaints text without OSC 133 on reattachment.
    # The previous connection must not leave its prompt controls behind.
    await pg.evaluate("active.open(current, false)")
    await ready(pg, sid, True)
    await part(pg, "historyOpen").click()
    await expect(status).to_be_empty()
    await expect(bar.get_by_role("button", name="上一个匹配")).to_be_disabled()
    assert keys.read_bytes() == expected


async def main():
    async with (
        web_ade() as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1400, "height": 860}) as pg,
    ):
        errors = []
        pg.set_default_timeout(7000)
        pg.on("pageerror", errors.append)
        await exercise(pg, root)
        assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
