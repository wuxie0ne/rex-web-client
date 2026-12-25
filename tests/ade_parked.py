"""Measure a hidden full-screen program while typing in another ADE tab."""

import asyncio
import statistics
import sys
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright

from ade.endpoint import Endpoint
from tests.ade_fixture import web_ade
from tests.terminal_journey_e2e import launch, received
from tests.ui import browser_env, ready, select_session, sign_in, tab_buttons, until

PROGRAM = r"""
import os, random, time, tty
tty.setraw(0)
rng = random.Random(0)
os.write(1, b'\x1b[?1049h\x1b[?1hWaiting')
while not os.path.exists("go"):
    time.sleep(0.005)
for i in range(240):
    os.write(1, b'\x1b[?2026h\x1b[H' + rng.randbytes(2048).hex().encode() + b'\x1b[?2026l')
    time.sleep(1 / 60)
os.write(1, b'\x1b[2J\x1b[HFinished')
open("done", "w").close()
while key := os.read(0, 128):
    with open("keys", "ab") as keys:
        keys.write(key)
"""


async def exercise(pg, root):
    host = Endpoint.from_config({"socket": str(root / "host.sock")})
    work = root / "busy"
    work.mkdir()
    row = await host.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "cwd": str(work),
            "argv": [sys.executable, "-I", "-c", PROGRAM],
        },
    )
    sid = "term:" + row["id"]
    other = root / "quiet"
    quiet = await launch(host, other)
    (other / "go").touch()
    lengths = []

    def observe(ws):
        if parse_qs(urlsplit(ws.url).query).get("session_id") == [sid]:
            ws.on(
                "framereceived",
                lambda data: (
                    lengths.append(len(data)) if isinstance(data, bytes) else None
                ),
            )

    pg.on("websocket", observe)
    await sign_in(pg, "en")
    await select_session(pg, sid, host="studio")
    await until(
        pg, "term.buffer.active.type === 'alternate' && active.owner === 'self'"
    )
    await select_session(pg, quiet, host="studio")
    await until(pg, "parked.size === 1 && active.owner === 'self'")
    cdp = await pg.context.new_cdp_session(pg)
    await cdp.send("Performance.enable")

    async def tasks():
        metrics = (await cdp.send("Performance.getMetrics"))["metrics"]
        return next(m["value"] for m in metrics if m["name"] == "TaskDuration")

    lengths.clear()
    before = await tasks()
    samples = []
    (work / "go").touch()
    async with asyncio.timeout(12):
        while not (work / "done").exists():
            start = time.perf_counter()
            await pg.keyboard.press("z")
            await received(other, b"z" * (len(samples) + 1))
            samples.append((time.perf_counter() - start) * 1000)
            await asyncio.sleep(0.1)
    await pg.wait_for_timeout(100)
    print(
        f"hidden frames={len(lengths)} bytes={sum(lengths)} tasks={await tasks() - before:.3f}s "
        f"key-to-file p50={statistics.median(samples):.1f} ms "
        f"p95={statistics.quantiles(samples, n=20)[18]:.1f} ms"
    )
    assert await pg.evaluate("parked.size === 0")
    assert 0 < sum(lengths) < 256 * 1024
    start = time.perf_counter()
    await tab_buttons(pg).first.click()
    await ready(pg, sid, False)
    await until(
        pg,
        """term.buffer.active.getLine(0).translateToString().startsWith("Finished")""",
    )
    print(f"return={(time.perf_counter() - start) * 1000:.0f} ms")
    await pg.keyboard.press("ArrowUp")
    await received(work, b"\x1bOA")
    await received(other, b"z" * len(samples))


async def main():
    async with (
        web_ade({}) as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        await exercise(pg, root)


if __name__ == "__main__":
    asyncio.run(main())
