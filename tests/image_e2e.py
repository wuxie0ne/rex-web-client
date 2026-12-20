"""Real C PTY. Exercise Kitty PNG output, a fresh Rex snapshot and deletion."""

import asyncio
import base64
import io
import secrets
from contextlib import redirect_stdout
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright

import server
from probe import cli
from tests.e2e import probe_sockets, until

# Draw a known pixel fixture. Split both the APC introducer and the payload.
PROGRAM = r"""
import os,tty,time
tty.setraw(0)
os.write(1,b'READY')
while True:
    key=os.read(0,1)
    if key==b'i':
        data=b'PAYLOAD'
        os.write(1,b'\033[4;3H\033_')
        time.sleep(.07)
        os.write(1,b'Ga=T,f=100,C=1,q=2,c=16,r=4,i=987,m=1;'+data[:64]+b'\033\\')
        time.sleep(.07)
        os.write(1,b'\033_Gm=0;'+data[64:]+b'\033\\\033[9;1HAFTER')
    if key==b'c':
        os.write(1,b'\033[2J\033[HCLEARED')
    if key==b'p':
        os.write(1,b'\033[4;3H\033_Ga=p,i=987,c=16,r=4,C=1,q=2\033\\')
    if key==b'd':
        os.write(1,b'\033_Ga=d,d=I,i=987,q=2\033\\\033[10;1HDELETED')
    if not key:break
"""


async def verify(pg, selector):
    target = pg.locator(".terminalImages " + selector)
    await target.wait_for()
    box = await target.bounding_box()
    screen = await pg.locator(".xterm-screen").bounding_box()
    cols, rows = await pg.evaluate("[term.cols,term.rows]")
    assert abs((box["y"] - screen["y"]) * rows / screen["height"] - 3) < 0.1
    assert abs((box["x"] - screen["x"]) * cols / screen["width"] - 2) < 0.1
    shot = Image.open(io.BytesIO(await target.screenshot()))
    assert shot.getpixel((10, 10))[:3] == (20, 211, 79)


async def run(browser, url, sid):
    pg = await browser.new_page()
    pg.set_default_timeout(8000)
    await pg.goto(url)
    await pg.fill("#login input", next(iter(server.codes)))
    await pg.click("#login button")
    await pg.click(f'#C button[data-session="{sid}"]')
    await until(
        pg,
        "term && !term.options.disableStdin && term.cols>90 && term.buffer.active.getLine(0).translateToString(true).includes('READY')",
    )
    await pg.keyboard.press("i")
    await until(
        pg, "term.buffer.active.getLine(8).translateToString(true).includes('AFTER')"
    )
    await verify(pg, "img")
    print(
        "C streamed Kitty PNG, split header and payload, cursor and pixels OK",
        flush=True,
    )
    await pg.reload()
    await pg.wait_for_selector("#access")
    assert await pg.evaluate("term.options.disableStdin")
    await verify(pg, "canvas")
    print("C read-only GHOSTSNP image position and pixels OK", flush=True)
    await pg.click("#access")
    await until(pg, "!term.options.disableStdin")
    await pg.keyboard.press("c")
    await until(
        pg, "term.buffer.active.getLine(0).translateToString(true).includes('CLEARED')"
    )
    assert not await pg.locator(".terminalImages > *").count()
    await pg.keyboard.press("p")
    await verify(pg, "canvas")
    await pg.keyboard.press("d")
    await until(
        pg, "term.buffer.active.getLine(9).translateToString(true).includes('DELETED')"
    )
    assert not await pg.locator(".terminalImages > *").count()
    print("Kitty delete by image id OK")


async def main():
    png = io.BytesIO()
    Image.new("RGB", (160, 80), (20, 211, 79)).save(png, "PNG")
    script = PROGRAM.replace("PAYLOAD", base64.b64encode(png.getvalue()).decode())
    with redirect_stdout(None):
        app = TestServer(server.make_app([]))
        await app.start_server()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            url = str(app.make_url("/")).rstrip("/")
            with patch.multiple(server, origin=url, secure=False, cookie="rwp"):
                sid = cli(
                    probe_sockets["C"],
                    "new",
                    "rw-png-" + secrets.token_hex(5),
                    "--shell=none",
                    "--",
                    "/usr/bin/python3",
                    "-c",
                    script,
                )
                try:
                    await run(browser, url, sid)
                finally:
                    cli(probe_sockets["C"], "kill", sid)
            await browser.close()
    finally:
        await app.close()


if __name__ == "__main__":
    asyncio.run(main())
