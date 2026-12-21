"""B headless Chromium keyboard -> C random reply -> screenshot, with Herdr control."""

import asyncio
import base64
import io
import math
import os
import re
import secrets
import subprocess
import termios
import time
from contextlib import asynccontextmanager

from aiohttp import web
from PIL import Image
from playwright.async_api import async_playwright

import server
from probe import cli
from rexapi import Rex, attach
from tests.e2e import probe_sockets, stop, tunnel, url
from tests.ui import until

# No local prediction. The two halves of each 64-cell strip must be complements.
CHILD = r"""
import os, secrets, termios, tty
old=termios.tcgetattr(0)
try:
    tty.setraw(0)
    assert not termios.tcgetattr(0)[3] & (termios.ECHO|termios.ICANON)
    def show(n):
        bits=f'{n:032b}{n^0xffffffff:032b}'
        row=''.join(('\033[48;2;0;255;0m ' if b=='1' else '\033[48;2;255;0;255m ') for b in bits)
        print('\033[?25l\033[H'+row+'\033[0m',end='',flush=True)
    show(0)
    while True:
        key=os.read(0,1)
        if not key or key==b'q':break
        if key==b'x':show(secrets.randbits(32))
finally:
    termios.tcsetattr(0,termios.TCSANOW,old)
"""


def test_alias():
    alias = os.environ.get("REX_TEST_SSH") or server.config.get("legacy_tunnel")
    if not alias or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", alias):
        raise SystemExit("Set REX_TEST_SSH to a trusted SSH alias")
    return alias


def remote(*cmd):
    return subprocess.check_output(
        ["ssh", "-o", "BatchMode=yes", test_alias(), *cmd], text=True, timeout=12
    )


@asynccontextmanager
async def rex_page(browser):
    path = probe_sockets["C"]
    sid = cli(
        path,
        "new",
        "measure-" + secrets.token_hex(5),
        "--shell=none",
        "--",
        "/usr/bin/python3",
        "-c",
        CHILD,
    )
    runner = web.AppRunner(server.make_app([]), access_log=None, shutdown_timeout=1)
    try:
        async with Rex(path) as r:
            ref = await attach(r, sid)
            server.temporary.add(("C", sid, ref["block_id"]))
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 17832).start()
        pg = await browser.new_page(viewport={"width": 1500, "height": 900})
        await pg.goto(url)
        await pg.fill("input", next(iter(server.codes)))
        await pg.click("form button")
        await pg.click(f'#C button[data-session="{sid}"]')
        await until(pg, "term && !term.options.disableStdin && term.cols>90")
        yield pg
        await pg.close()
    finally:
        await runner.cleanup()
        cli(path, "kill", sid)


@asynccontextmanager
async def herdr_page(browser):
    name = "rwp-" + secrets.token_hex(7)
    assert name not in remote("herdr", "session", "list")
    pg = await browser.new_page(viewport={"width": 1500, "height": 900})
    await pg.add_style_tag(path="node_modules/@xterm/xterm/css/xterm.css")
    await pg.add_script_tag(path="node_modules/@xterm/xterm/lib/xterm.js")
    fd, slave = os.openpty()
    termios.tcsetwinsize(slave, (32, 120))
    env = {k: v for k, v in os.environ.items() if not k.startswith("HERDR")}
    env.update(TERM="xterm-256color", COLORTERM="truecolor")
    proc = await asyncio.to_thread(
        subprocess.Popen,
        ["herdr", "--remote", test_alias(), "--session", name],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        start_new_session=True,
    )
    os.close(slave)
    await pg.expose_function("sendKeys", lambda text: os.write(fd, text.encode()))
    await pg.evaluate("""()=>{
        window.term=new Terminal({cols:120,rows:32,fontSize:14});
        term.open(document.body);term.onData(data=>window.sendKeys(data));term.focus()
    }""")

    async def pump():
        while True:
            data = await asyncio.to_thread(os.read, fd, 65536)
            if not data:
                break
            await pg.evaluate(
                "str=>term.write(Uint8Array.from(atob(str),c=>c.charCodeAt(0)))",
                base64.b64encode(data).decode(),
            )

    task = asyncio.create_task(pump())
    try:
        await until(
            pg,
            "name=>Array.from({length:32},(_,i)=>term.buffer.active.getLine(i).translateToString()).join('').includes(name)",
            remote("hostname").strip(),
        )
        encoded = base64.b64encode(CHILD.encode()).decode()
        await pg.evaluate(
            """data=>window.sendKeys("exec /usr/bin/python3 -c 'import base64;exec(base64.b64decode(\\""+data+"\\"))'\\r")""",
            encoded,
        )
        yield pg
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if proc.poll() is None:
            stop(proc)
        os.close(fd)
        await pg.close()
        if name in remote("herdr", "session", "list"):
            remote("herdr", "session", "stop", name)
            remote("herdr", "session", "delete", name)


def decode(image, cols, rows):
    # Only inspect rendered pixels, never the terminal buffer for timing.
    width, height = image.size
    for y in range(5):
        bits = ""
        for x in range(cols):
            r, g, b = image.getpixel(
                (int((x + 0.5) * width / cols), int((y + 0.5) * height / rows))
            )[:3]
            bits += (
                "1"
                if g > 185 and max(r, b) < 75
                else "0"
                if min(r, b) > 185 and g < 75
                else "-"
            )
        for match in re.finditer("[01]{64}", bits):
            n = int(match[0], 2)
            if (n >> 32) ^ (n & 0xFFFFFFFF) == 0xFFFFFFFF:
                return n >> 32


async def measure(pg, label, rounds, screen=".xterm-screen"):
    await pg.bring_to_front()
    await pg.evaluate("term.focus()")
    rect = await pg.locator(screen).bounding_box()
    cols, rows = await pg.evaluate("[term.cols,term.rows]")
    cdp = await pg.context.new_cdp_session(pg)

    async def frame():
        shot = await cdp.send(
            "Page.captureScreenshot",
            {
                "format": "png",
                "clip": {**rect, "height": rect["height"] * 5 / rows, "scale": 1},
            },
        )
        return decode(Image.open(io.BytesIO(base64.b64decode(shot["data"]))), cols, 5)

    async with asyncio.timeout(12):
        while await frame() != 0:
            await asyncio.sleep(0.05)
    seen = {0}
    times = []
    for i in range(rounds + 3):
        start = time.perf_counter()
        await pg.keyboard.press("x")
        async with asyncio.timeout(5):
            while True:
                marker = await frame()
                if marker is not None and marker not in seen:
                    break
        elapsed = round(1000 * (time.perf_counter() - start), 1)
        if i >= 3:
            times.append(elapsed)
        seen.add(marker)
        await asyncio.sleep(0.05)
    print(
        label,
        times,
        "p50",
        sorted(times)[math.ceil(0.5 * rounds) - 1],
        "p95",
        sorted(times)[math.ceil(0.95 * rounds) - 1],
        flush=True,
    )


async def main():
    assert server.origin == url
    ssh = await tunnel()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            for label, context in [("Rex", rex_page), ("Herdr", herdr_page)]:
                async with context(browser) as pg:
                    await measure(pg, label, 40)
            await browser.close()
    finally:
        stop(ssh)


if __name__ == "__main__":
    asyncio.run(main())
