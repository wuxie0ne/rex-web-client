"""Measure key-to-render latency on a private Rex terminal in Chromium."""

import asyncio
import base64
import io
import math
import re
import secrets
import time

from PIL import Image

from probe import cli
from tests.isolated import display_workspace
from tests.ui import select_session, sign_in, until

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


async def measure(pg, label, rounds, screen=".terminalGrid"):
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
    async with display_workspace() as (browser, _, path):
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
        try:
            pg = await browser.new_page(viewport={"width": 1500, "height": 900})
            await sign_in(pg, "en")
            await select_session(pg, sid, host="C")
            await until(pg, "term.cols > 90")
            await measure(pg, "Local Rex", 40)
        finally:
            cli(path, "kill", sid)


if __name__ == "__main__":
    asyncio.run(main())
