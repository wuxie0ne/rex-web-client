"""Local Rex history restoration and fragmented terminal animation checks."""

import asyncio
import base64
import io
import secrets
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright, expect

import server
from machines import Machines
from probe import cli
from tests.e2e import until
from tests.https_live_test import browser_env


async def run(tmp, registry, sid):
    with redirect_stdout(None):
        app = TestServer(server.make_app([], registry=registry), shutdown_timeout=1)
        await app.start_server()
    try:
        origin = str(app.make_url("/")).rstrip("/")
        with patch.multiple(server, origin=origin, secure=False, cookie="rwp"):
            async with async_playwright() as p:
                b = await p.chromium.launch(env=browser_env())
                pg = await b.new_page()
                pg.set_default_timeout(8000)
                errors = []
                pg.on("pageerror", errors.append)
                await pg.goto(origin)
                await pg.fill("#login input", next(iter(server.codes)))
                await pg.click("#login button")
                await pg.click(f'#local button[data-session="{sid}"]')
                await expect(pg.locator("#access")).to_have_text("Disable input")
                await exercise(pg)
                await mobile(pg)
                assert not errors, errors
                await b.close()
    finally:
        await app.close()


PROGRAM = r"""
import time
def output(s):
    print(s, end="", flush=True)

input('READY')
for n in range(5500):print(f'log-{n:05}')
input('HISTORY')
time.sleep(.5)
for n in range(30):print('NEW OUTPUT',n)
input('CONTINUE')
output('\x1b[?1049h\x1b[?25l\x1b[2J\x1b[HSTAGE')
input()
for style in ('split', 'color'):
    start=time.monotonic()
    for i in range(54):
        if style=='split':
            output('\x1b[H\x1b[2J')
            time.sleep(.010)
            payload=('FRAME %03d'%i+'  #' * 20+'\r\n')*16
        else:
            payload='\x1b[HFRAME %03d'%i
            for y in range(20):
                payload+=f'\x1b[{y+2};1H'+''.join(f'\x1b[38;2;{(i*3+x)%256};{y*10};180m▀' for x in range(76))
            payload='\x1b[?2026h'+payload+'\x1b[0m\x1b[?2026l'
        output(payload)
        time.sleep(max(0,start+(i+1)/30-time.monotonic()))
    output('\x1b[HEND-'+style)
    input()
output('\x1b[?25h\x1b[?1049l')
input('RETURNED')
for png in ['FIRST_PNG', 'SECOND_PNG']:
    output('\x1b[H\x1b_Ga=T,f=100,C=1,q=2,c=8,r=3,i=42;'+png+'\x1b\\')
    input()
output('\x1b_Ga=d,d=I,i=42,q=2\x1b\\')
input('DONE')
"""


async def exercise(pg):
    press = pg.keyboard.press
    await until(pg, "term && term.cols>=80 && !term.options.disableStdin")
    await until(
        pg,
        "term.buffer.active.getLine(0)?.translateToString(true).includes('READY') && term.cols>80",
    )
    await pg.evaluate("term.focus()")
    await press("Enter")
    await until(
        pg,
        "term.buffer.normal.baseY===5000 && term.buffer.normal.getLine(5000+term.rows-1)?.translateToString(true).includes('HISTORY')",
    )
    await pg.mouse.move(720, 320)
    await pg.mouse.wheel(0, -540)
    await until(pg, "term.buffer.active.viewportY < 5000")
    await press("Control+Shift+f")
    query = pg.locator(".terminalFind input")
    await query.fill("log-01000")
    await until(
        pg, "term.getSelection()==='log-01000' && term.buffer.active.viewportY<1000"
    )
    await press("Escape")
    await expect(query).to_be_hidden()
    await pg.click("#historyBottom")
    await until(pg, "term.buffer.active.viewportY===5000")
    await press("Enter")
    await pg.evaluate("term.scrollLines(-120)")
    await asyncio.sleep(0.2)
    first = "()=>{const a=term.buffer.active;return a.getLine(a.viewportY).translateToString(true)}"
    before = await pg.evaluate(first)
    await until(
        pg,
        "term.buffer.normal.getLine(term.buffer.normal.baseY+term.rows-1)?.translateToString(true).includes('CONTINUE')",
    )
    assert await pg.evaluate(first) == before and before.startswith("log-"), before
    await pg.click("#historyBottom")
    await until(pg, "term.buffer.active.viewportY===5000")
    print("Wheel, search, jump to bottom and scroll position under output OK")
    await press("Enter")
    await until(pg, "term.buffer.active.type==='alternate'")
    for style in ["split", "color"]:
        await pg.evaluate("""()=>{
          window.samples=[];
          window.sub=term.onRender(()=>{
            let a=term.buffer.active;
            samples.push([performance.now(),a.getLine(0).translateToString(true).trim().slice(0,9)]);
          })
        }""")
        await press("Enter")
        await until(
            pg,
            "s=>term.buffer.active.getLine(0).translateToString(true).startsWith(s)",
            "END-" + style,
        )
        await asyncio.sleep(0.1)
        times = await pg.evaluate("()=>{sub.dispose();return samples}")
        frames = {s for _, s in times if s.startswith("FRAME")}
        blanks = sum(not s for _, s in times)
        print(
            style,
            "unique",
            len(frames),
            "blank",
            blanks,
            "ms",
            round(times[-1][0] - times[0][0]),
            "renderer",
            await pg.evaluate("term.element.closest('article').dataset.renderer"),
            flush=True,
        )
        assert frames and blanks < 5, times
    if await pg.evaluate("term.element.closest('article').dataset.renderer==='dom'"):
        await until(pg, "document.querySelectorAll('.xterm-rows canvas').length>=19")
        assert await pg.evaluate("""()=>{
          const canvas=document.querySelector('.xterm-rows canvas');
          const data=canvas.getContext('2d').getImageData(0,0,1,2).data;
          const screen=term.element.querySelector('.xterm-screen');
          return data[0]===159 && data[2]===180 && data[3]===255 && data[7]===0 &&
            Math.abs(canvas.clientWidth - 76*screen.clientWidth/term.cols)<2 &&
            Math.abs(canvas.getBoundingClientRect().top-screen.getBoundingClientRect().top-screen.clientHeight/term.rows)<2 &&
            Math.abs(canvas.clientHeight - screen.clientHeight/term.rows)<2;
        }""")
    await pg.reload()
    await expect(pg.locator("#access")).to_have_text("Enable input")
    assert await pg.evaluate("""term.buffer.active.type==='alternate' &&
        term.buffer.normal.baseY===5000 &&
        term.buffer.active.getLine(0).translateToString(true).startsWith('END-color')""")
    await pg.click("#access")
    await expect(pg.locator("#access")).to_have_text("Disable input")
    await press("Enter")
    await until(pg, "term.buffer.active.type==='normal'")
    await until(
        pg,
        "term.buffer.normal.baseY===5000 && term.buffer.normal.getLine(0).translateToString(true).startsWith('log-')",
    )
    print("Reload inside alternate screen and return to primary history OK")

    for color in [(229, 93, 84), (15, 188, 139)]:
        await press("Enter")
        img = pg.locator(".terminalImages img")
        await img.wait_for()
        await until(
            pg,
            "() => {const img=document.querySelector('.terminalImages img');return img && img.src!==window.lastURL && img.complete}",
        )
        assert await img.evaluate("""el=>{
          window.lastURL=el.src;
          window.firstImage??=el;
          return el===firstImage;
        }""")
        assert (
            Image.open(io.BytesIO(await img.screenshot())).getpixel((5, 5))[:3] == color
        )
    await press("Enter")
    await expect(img).to_have_count(0)
    print("In-place Kitty PNG update, pixels and removal OK")


async def mobile(pg):
    await pg.click("#access")
    await expect(pg.locator("#access")).to_have_text("Enable input")
    await pg.click("#machineOpen")
    for limit in ["50000", "10000"]:
        await pg.select_option("#scrollback", limit)
        assert await pg.evaluate("term.options.scrollback") == int(limit)
    await pg.click("#machineClose")
    await pg.set_viewport_size({"width": 390, "height": 844})
    await pg.locator(".lockedSearch").click()
    await pg.fill(".terminalFind input", "log-02500")
    await until(pg, "term.getSelection()==='log-02500'")
    await until(
        pg,
        """()=>{
        const y=term.getSelectionPosition().start.y-term.buffer.active.viewportY;
        return y>=0 && y<term.rows;
    }""",
    )
    await pg.locator(".terminalFind button").last.click()
    await pg.click("#historyBottom")
    await until(pg, "term.buffer.active.viewportY===term.buffer.active.baseY")
    cdp = await pg.context.new_cdp_session(pg)
    await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    for y in [230, 270, 330, 390, 450]:
        await cdp.send(
            "Input.dispatchTouchEvent",
            {
                "type": "touchStart" if y == 230 else "touchMove",
                "touchPoints": [{"x": 120, "y": y}],
            },
        )
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    await until(pg, "term.buffer.active.viewportY<term.buffer.active.baseY-3")
    assert await pg.evaluate("term.options.disableStdin")
    await pg.reload()
    await until(pg, "prefs.scrollback===10000")
    print("History preference, read-only mobile search and touch scroll OK")


def png(color):
    out = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


async def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        registry = Machines({"ssh_targets": []}, tmp / "machines.json")
        sid = cli(
            registry.socket,
            "new",
            "display-" + secrets.token_hex(5),
            "--cwd",
            d,
            "--shell=none",
            "--",
            sys.executable,
            "-u",
            "-c",
            PROGRAM.replace("FIRST_PNG", png((229, 93, 84))).replace(
                "SECOND_PNG", png((15, 188, 139))
            ),
        )
        try:
            await run(tmp, registry, sid)
        finally:
            cli(registry.socket, "kill", sid)


if __name__ == "__main__":
    asyncio.run(main())
