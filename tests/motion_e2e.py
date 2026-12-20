"""Measure cursor movement and real clipboard paste on a disposable C PTY."""

import asyncio
import hashlib
import itertools
import os
import secrets
from contextlib import redirect_stdout
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

import server
from probe import cli
from tests.e2e import probe_sockets, until

PAYLOAD = "项目-1234567890 " * 4096
PROGRAM = r"""
import os, tty, hashlib
tty.setraw(0)
# Scrollback followed by a cleared screen and a prompt above blank rows.
os.write(1,b'history\r\n'*140+b'\x1b[2J\x1b[HREADY'+b'\r\n'*8)
if os.read(0,1)!=b'\x03':
    raise RuntimeError("missing interrupt")
payload=bytearray()
while True:
    data=os.read(0,4096)
    if not data:break
    payload.extend(data)
    os.write(1,data)
    if len(payload)>=SIZE:
        os.write(1,b'\r\n'+hashlib.sha256(payload).hexdigest().encode())
        break
import time
time.sleep(60)
"""

START = """track=>{
 const grid=term.element.querySelector('.xterm-screen'), cursor=grid.querySelector('.cursorGlide');
 const cell=grid.getBoundingClientRect().width/term.cols;
 const left=grid.getBoundingClientRect().left;
 const frames=[];
 let paints=0, id;
 const listener=term.onRender(()=>paints++);
 function sample(t){
   const b=term.buffer.active;
   const x=!track || getComputedStyle(cursor).opacity==="0"?b.cursorX:(cursor.getBoundingClientRect().left-left)/cell;
   frames.push([t,x,b.cursorX]);
   id=requestAnimationFrame(sample);
 }
 id=requestAnimationFrame(sample);
 window.endMotion=()=>{cancelAnimationFrame(id);listener.dispose();return {frames,paints}};
}"""


async def paste_text(pg):
    await pg.evaluate("""()=>{
        window.nativePastes=0;
        term.textarea.addEventListener('input',event=>{
            if(event.inputType==='insertFromPaste')nativePastes++;
        });
    }""")
    await pg.keyboard.press("Control+v")
    assert await pg.evaluate("nativePastes===0 && !term.textarea.value")


async def report(pg, label):
    await pg.wait_for_timeout(300)
    data = await pg.evaluate("endMotion()")
    frames = data["frames"]
    gaps = sorted(b[0] - a[0] for a, b in itertools.pairwise(frames))
    print(
        label,
        "paints",
        data["paints"],
        "rAF p50/p95/max ms",
        *[round(gaps[int(i * (len(gaps) - 1))], 1) for i in (0.5, 0.95, 1)],
    )
    if label == "type":
        moving = [(x, t) for _, x, t in frames if 0 < t < 64]
        print(
            "tracking frames",
            len(moving),
            "max lag (cells)",
            round(max(t - x for x, t in moving), 2),
            "stalls",
            sum(
                abs(b[0] - a[0]) < 0.01 and b[1] > a[1]
                for a, b in itertools.pairwise(moving)
            ),
        )
        assert abs(frames[-1][1] - 64) < 0.01


async def exercise(browser, url, sid):
    pg = await browser.new_page(
        viewport={"width": 1440, "height": 900},
        permissions=["clipboard-read", "clipboard-write"],
    )
    await pg.goto(url)
    await pg.fill("#login input", next(iter(server.codes)))
    await pg.click("#login button")
    await pg.click(f'#C button[data-session="{sid}"]')
    await until(
        pg,
        "term && !term.options.disableStdin && term.cols>80 && term.buffer.active.getLine(term.buffer.active.baseY).translateToString(true)==='READY'",
    )
    # Reattach at the fitted size. The prompt must stay on row 0 and the
    # first input on row 8 rather than overwriting the scrollback.
    await pg.reload()
    await until(pg, "term && term.options.disableStdin && term.buffer.active.baseY>0")
    assert await pg.evaluate("""()=>{
      const b=term.buffer.active;
      return b.getLine(b.baseY).translateToString(true)==='READY' && b.cursorY===8;
    }""")
    await pg.click("article.focused [data-part=access]")
    await until(pg, "!term.options.disableStdin")
    await pg.evaluate("term.focus()")
    await pg.wait_for_timeout(400)
    # Without a selection Ctrl+C must still reach the raw PTY.
    await pg.keyboard.press("Control+c")
    await pg.evaluate(START, True)
    await pg.evaluate("""()=>new Promise(resolve=>{
      let n=0;
      function key(){
        term.input('x',true);
        if(++n<64)requestAnimationFrame(key);
        else resolve();
      }
      requestAnimationFrame(key);
    })""")
    await until(pg, "term.buffer.active.cursorX===64")
    await report(pg, "type")
    assert await pg.evaluate("""()=>{
      const b=term.buffer.active;
      return b.getLine(b.baseY+8).translateToString(true)==='x'.repeat(64);
    }""")
    print("Prompt and input match snapshot rows after fit and reload")
    await pg.evaluate("s=>navigator.clipboard.writeText(s)", PAYLOAD)
    await pg.evaluate(START, False)
    await paste_text(pg)
    await until(
        pg,
        "s=>{const b=term.buffer.active;return b.getLine(b.baseY+b.cursorY).translateToString(true)===s}",
        hashlib.sha256(("x" * 64 + PAYLOAD).encode()).hexdigest(),
    )
    await report(pg, "paste")
    print("C echoed and verified", len(PAYLOAD.encode()), "clipboard bytes")
    await pg.close()


async def exercise_pi(browser, url, sid):
    pg = await browser.new_page(
        viewport={"width": 1440, "height": 900},
        permissions=["clipboard-read", "clipboard-write"],
    )
    await pg.goto(url)
    await pg.fill("#login input", next(iter(server.codes)))
    await pg.click("#login button")
    await pg.click(f'#C button[data-session="{sid}"]')
    await until(pg, "term && !term.options.disableStdin && term.cols>80")
    inverse = """()=>{const b=term.buffer.active;return term._core.coreService.isCursorHidden && b.getLine(b.baseY+b.cursorY).getCell(b.cursorX)?.isInverse()}"""
    await until(pg, inverse)
    await pg.evaluate("term.focus()")
    await pg.wait_for_timeout(400)
    await pg.evaluate("""()=>{
      const layer=term.element.querySelector('.cursorGlide');
      window.samples=[];
      window.record=true;
      function frame(t){
        if(!record)return;
        const b=term.buffer.active;
        samples.push([t,b.cursorX,layer.style.opacity==='1'?layer.style.transform:null]);
        requestAnimationFrame(frame);
      }
      frame(performance.now());
    }""")
    await pg.keyboard.type("x" * 40, delay=20)
    await until(pg, "term.buffer.active.cursorX===41")
    await pg.wait_for_timeout(350)

    async def sample(label):
        samples = await pg.evaluate("samples.splice(0)")
        times = sorted(b[0] - a[0] for a, b in itertools.pairwise(samples))
        positions = {s[2] for s in samples if s[2]}
        print(
            "Pi",
            label,
            "animated positions",
            len(positions),
            "rAF p95/max ms",
            round(times[int(len(times) * 0.95)], 1),
            round(max(times), 1),
        )
        assert len(positions) >= 3 and samples[-1][2] is None
        assert await pg.evaluate(inverse)

    await sample("type")
    # Real drag, then the platform copy chord. An accidental ETX clears Pi's draft.
    await pg.evaluate("navigator.clipboard.writeText('before-selection')")
    rect = await pg.locator("article.focused .xterm-screen").bounding_box()
    cols, rows, y, mouse = await pg.evaluate(
        "[term.cols,term.rows,term.buffer.active.cursorY,term.modes.mouseTrackingMode]"
    )
    cy = rect["y"] + (y + 0.5) * rect["height"] / rows
    cell = rect["width"] / cols
    if mouse != "none":
        await pg.mouse.move(rect["x"] + cell * 2, cy)
        await pg.mouse.down()
        await pg.mouse.move(rect["x"] + cell * 18, cy, steps=10)
        await pg.mouse.up()
        await until(
            pg, "async()=>await navigator.clipboard.readText()==='x'.repeat(17)"
        )
        print("Pi mouse release copied via OSC 52")
        await pg.evaluate("navigator.clipboard.writeText('before-selection')")
        await pg.keyboard.down("Shift")
    await pg.mouse.move(rect["x"] + cell * 2, cy)
    await pg.mouse.down()
    await pg.mouse.move(rect["x"] + cell * 18, cy, steps=10)
    await pg.mouse.up()
    if mouse != "none":
        await pg.keyboard.up("Shift")
    selected = await pg.evaluate("term.getSelection()")
    assert selected == "x" * 16, (mouse, selected)
    await pg.keyboard.press("Control+c")
    await pg.wait_for_timeout(250)
    copied = await pg.evaluate("navigator.clipboard.readText()")
    assert copied == selected and await pg.evaluate(
        "term.buffer.active.cursorX===41"
    ), (mouse, copied)
    print("Pi drag and Ctrl+C copied 16 characters, draft preserved", mouse)
    await pg.evaluate(
        r"""()=>new Promise(done=>term.write('\x1b]52;c;eWFuaw==\x07',done))"""
    )
    await until(pg, "async()=>await navigator.clipboard.readText()==='yank'")
    await pg.evaluate("samples.splice(0)")
    await pg.evaluate("s=>navigator.clipboard.writeText(s)", PAYLOAD)
    await paste_text(pg)
    await until(
        pg,
        "()=>{const b=term.buffer.active;return b.getLine(b.baseY+b.cursorY).translateToString(true).includes('57344 chars')}",
    )
    await pg.wait_for_timeout(400)
    await sample("paste")
    await pg.close()


async def main():
    with redirect_stdout(None):
        app = TestServer(server.make_app([]))
        await app.start_server()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            url = str(app.make_url("/")).rstrip("/")
            with patch.multiple(server, origin=url, secure=False, cookie="rwp"):
                if os.getenv("PI_MOTION"):
                    sid = cli(
                        probe_sockets["C"],
                        "new",
                        "rw-pi-" + secrets.token_hex(4),
                        "--shell=none",
                        "--",
                        "/bin/bash",
                        "-lc",
                        "cd /tmp && exec $HOME/.local/share/pnpm/bin/pi --offline --no-session",
                    )
                    try:
                        await exercise_pi(browser, url, sid)
                    finally:
                        cli(probe_sockets["C"], "kill", sid)
                    return
                sid = cli(
                    probe_sockets["C"],
                    "new",
                    "rw-motion-" + secrets.token_hex(4),
                    "--shell=none",
                    "--",
                    "/usr/bin/python3",
                    "-c",
                    PROGRAM.replace("SIZE", str(64 + len(PAYLOAD.encode()))),
                )
                try:
                    await exercise(browser, url, sid)
                finally:
                    cli(probe_sockets["C"], "kill", sid)
            await browser.close()
    finally:
        await app.close()


if __name__ == "__main__":
    asyncio.run(main())
