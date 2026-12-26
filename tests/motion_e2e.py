"""Measure cursor movement and real clipboard paste on a disposable C PTY."""

import asyncio
import hashlib
import itertools
import secrets

from tests.gateway import login_code
from tests.isolated import display_workspace, launch_terminal
from tests.ui import until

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
 const grid=term.grid, cursor=term.textarea;
 const cell=grid.getBoundingClientRect().width/term.cols;
 const left=grid.getBoundingClientRect().left;
 const frames=[];
 let paints=0, id;
 const listener=term.onRender(()=>paints++);
 function sample(t){
   const b=term.buffer.active;
   const x=!track?b.cursorX:(cursor.getBoundingClientRect().left-left)/cell;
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
    await pg.keyboard.press("Control+Shift+v")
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
    await pg.fill("#login input", await login_code())
    await pg.click("#login button")
    await pg.click(f'[data-host=studio] button[data-session="{sid}"]')
    await until(
        pg,
        "term && !term.options.disableStdin && term.cols>80 && term.buffer.active.getLine(term.buffer.active.baseY).translateToString(true)==='READY'",
    )
    # Reattach at the fitted size. The prompt must stay on row 0 and the
    # first input on row 8 rather than overwriting the scrollback.
    await pg.click("#terminalInputToggle")
    await pg.reload()
    await until(pg, "term && term.options.disableStdin && term.buffer.active.baseY>0")
    assert await pg.evaluate("""()=>{
      const b=term.buffer.active;
      return b.getLine(b.baseY).translateToString(true)==='READY' && b.cursorY===8;
    }""")
    await pg.click("#terminalInputToggle")
    await until(pg, "!term.options.disableStdin")
    await pg.evaluate("term.focus()")
    await pg.wait_for_timeout(400)
    # Without a selection Ctrl+C must still reach the raw PTY.
    await pg.keyboard.press("Control+c")
    await pg.evaluate(START, True)
    await pg.evaluate("""()=>new Promise(resolve=>{
      let n=0;
      function key(){
        term.input('x');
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


async def main():
    async with display_workspace() as (browser, url, socket):
        sid = await launch_terminal(
            socket,
            "rw-motion-" + secrets.token_hex(4),
            "/usr/bin/python3",
            "-c",
            PROGRAM.replace("SIZE", str(64 + len(PAYLOAD.encode()))),
        )
        await exercise(browser, url, sid)


if __name__ == "__main__":
    asyncio.run(main())
