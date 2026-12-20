"""Stress the actual C PTY, then verify key latency from remote-generated pixels."""

import asyncio
import base64
import os
import secrets
import time
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

import server
from probe import cli
from tests.e2e import probe_sockets, until
from tests.latency import CHILD, measure

LOAD = r"""
        if key==b'l':
            line='\x1b[36m运行中\x1b[0m | 中文混排 | 1234567890 | build step [####################]\r\n'.encode()
            for n in range(100):
                os.write(1,line*100)
            os.write(1,b'LOG_END')
        if key in (b't',b'r'):
            import time, select
            os.write(1,b'\033[?1049h\033[2J')
            show(0)
            for i in range(180 if key==b't' else 1200):
                if select.select([0],[],[],0)[0]:
                    event=os.read(0,1)
                    if event==b'z':break
                    if event==b'x':
                        show(secrets.randbits(32))
                rows=''.join(f'\033[{j+2};1H\033[3{j%7+1}m项目 {j:02} · frame {i:03} | '+('='*(i%40)).ljust(40) for j in range(20))
                os.write(1,(rows+'\033[0m').encode())
                time.sleep(1/60)
            os.write(1,b'\033[23;1HTUI_END')
        if key==b'e':
            os.write(1,b'\033[?1049l\033[2J')
            show(0)
        if key==b's':
            size=os.get_terminal_size()
            os.write(1,f'\033[H{size.columns}x{size.lines}\033[K'.encode())
"""
PROGRAM = CHILD.replace("        if key==", LOAD + "        if key==")
START = """()=>{
 let prev=performance.now();window.timings=[];window.recording=true;
 function frame(t){if(!window.recording)return;timings.push(t-prev);prev=t;requestAnimationFrame(frame)}
 requestAnimationFrame(frame)
}"""
END = """()=>{window.recording=false;return timings.slice(1).sort((a,b)=>a-b)}"""


async def ghostty_probe(pg, path):
    # Playwright-only substitution. Keep the production CSP and serve the
    # identical embedded WASM bytes on the isolated test origin.
    dist = Path(path) / "dist"
    wasm = (dist / "ghostty-vt.wasm").read_bytes()
    script = (dist / "ghostty-web.umd.cjs").read_bytes()
    embedded = b"data:application/wasm;base64," + base64.b64encode(wasm)
    assert embedded in script
    await pg.route(
        "**/addon-fit.js",
        lambda route: route.fulfill(
            body=script.replace(embedded, b"/ghostty-vt.wasm"),
            content_type="text/javascript",
        ),
    )
    await pg.route(
        "**/ghostty-vt.wasm",
        lambda route: route.fulfill(body=wasm, content_type="application/wasm"),
    )


async def exercise(browser, url, sid, mode):
    pg = await browser.new_page(viewport={"width": 1440, "height": 900})
    pg.set_default_timeout(12000)
    alternative = mode == "ghostty"
    screen = "#screen canvas" if alternative else ".xterm-screen"
    if alternative:
        await ghostty_probe(pg, os.environ["GHOSTTY_WEB"])
    await pg.goto(url)
    await pg.evaluate(
        "mode=>localStorage.rexAppearance=JSON.stringify({renderer:mode})",
        "dom" if alternative else mode,
    )
    await pg.fill("#login input", next(iter(server.codes)))
    await pg.click("#login button")
    if alternative:
        await pg.wait_for_selector("#C button[data-session]")
        await pg.evaluate("""async()=>{
          await GhosttyWeb.init();
          window.FitAddon=GhosttyWeb;
          window.Terminal=class extends GhosttyWeb.Terminal {
            attachCustomKeyEventHandler(fn){super.attachCustomKeyEventHandler(e=>!fn(e))}
          }
        }""")
    await pg.click(f'#C button[data-session="{sid}"]')
    await until(pg, "term && !term.options.disableStdin && term.cols>90")
    renderer = (
        "ghostty" if alternative else await pg.evaluate("active.root.dataset.renderer")
    )
    sizes = [(1080, 780), (1440, 900)]
    if alternative and os.getenv("MATCH_GRID"):
        # B's Chromium at DPR 1 uses 9 x 16 CSS pixels per Ghostty cell.
        sizes.append((1449, 612))
    for w, h in sizes:
        await pg.set_viewport_size({"width": w, "height": h})
        await until(
            pg,
            """selector=>{const box=document.querySelector('#screen'),screen=document.querySelector(selector);const w=box.clientWidth-screen.clientWidth,h=box.clientHeight-screen.clientHeight;return w>=0&&w<30&&h>=0&&h<30}""",
            screen,
        )
        await pg.keyboard.press("s")
        await until(
            pg,
            "term.buffer.active.getLine(0).translateToString(true)===term.cols+'x'+term.rows",
        )
    if os.getenv("MATCH_GRID"):
        assert await pg.evaluate("[term.cols,term.rows]") == [123, 34]
    print(
        "PTY matches window after resize",
        mode,
        renderer,
        await pg.evaluate("[term.cols,term.rows]"),
        flush=True,
    )
    for key, condition in [
        (
            "l",
            "term.buffer.active.getLine(term.buffer.active.length-term.rows+term.buffer.active.cursorY).translateToString(true).includes('LOG_END')",
        ),
        (
            "t",
            "term.buffer.active.type==='alternate' && term.buffer.active.getLine(22).translateToString(true).includes('TUI_END')",
        ),
    ]:
        await pg.evaluate(START)
        start = time.perf_counter()
        await pg.keyboard.press(key)
        await until(pg, condition)
        elapsed = time.perf_counter() - start
        await pg.evaluate(
            "()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))"
        )
        gaps = await pg.evaluate(END)
        print(
            renderer,
            key,
            "seconds",
            round(elapsed, 3),
            "rAF samples",
            len(gaps),
            "p95/max ms",
            round(gaps[int(0.95 * len(gaps))], 1),
            round(max(gaps), 1),
            "over 50ms",
            sum(x > 50 for x in gaps),
            flush=True,
        )
    assert await pg.evaluate(
        "term.buffer.active.getLine(1).translateToString(true).includes('项目 00 · frame 179')"
    )
    await pg.keyboard.press("e")
    await until(pg, "term.buffer.active.type==='normal'")
    await measure(pg, renderer, 16, screen)
    await pg.keyboard.press("r")
    await until(
        pg,
        "term.buffer.active.type==='alternate' && term.buffer.active.getLine(1).translateToString(true).includes('项目')",
    )
    await measure(pg, renderer + " loaded", 12, screen)
    assert not await pg.evaluate(
        "term.buffer.active.getLine(22).translateToString(true).includes('TUI_END')"
    )
    await pg.keyboard.press("z")
    await until(
        pg, "term.buffer.active.getLine(22).translateToString(true).includes('TUI_END')"
    )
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
                for mode in (
                    ("ghostty",)
                    if os.getenv("GHOSTTY_WEB")
                    else ("auto", "webgl", "dom")
                ):
                    sid = cli(
                        probe_sockets["C"],
                        "new",
                        "rw-render-" + secrets.token_hex(4),
                        "--shell=none",
                        "--",
                        "/usr/bin/python3",
                        "-c",
                        PROGRAM,
                    )
                    try:
                        await exercise(browser, url, sid, mode)
                    finally:
                        cli(probe_sockets["C"], "kill", sid)
            await browser.close()
    finally:
        await app.close()


if __name__ == "__main__":
    asyncio.run(main())
