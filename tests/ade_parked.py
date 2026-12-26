"""Measure a hidden terminal while typing in another ADE tab."""

import argparse
import asyncio
import re
import statistics
import sys
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright

from tests.ade_fixture import web_ade
from tests.host_client import HostClient
from tests.terminal_journey_e2e import launch, received
from tests.ui import browser_env, ready, select_session, sign_in, tab_buttons, until

PROGRAM = r"""
import os, random, sys, time, tty
tty.setraw(0)
rng = random.Random(0)
logs = sys.argv[1] != "tui"
if sys.argv[1] == "history":
    os.write(1, b"earlier line\r\n" * 120)
os.write(1, (b"" if logs else b"\x1b[?1049h") + b"\x1b[?1hWaiting")
while not os.path.exists("go"):
    time.sleep(0.005)
for i in range(240):
    data = rng.randbytes(2048).hex().encode()
    if logs:
        os.write(1, b"".join(data[n:n+64] + b"\r\n" for n in range(0, len(data), 64)))
    else:
        os.write(1, b'\x1b[?2026h\x1b[H' + data + b'\x1b[?2026l')
    time.sleep(1 / 60)
os.write(1, b"Finished" if logs else b"\x1b[2J\x1b[HFinished")
open("done", "w").close()
while key := os.read(0, 128):
    with open("keys", "ab") as keys:
        keys.write(key)
"""


async def exercise(pg, root, mode, hold, slow_probes):
    logs = mode != "tui"
    host = HostClient(root / "host.sock")
    work = root / "busy"
    work.mkdir()
    row = await host.request(
        "terminals",
        {
            "action": "create",
            "key": str(uuid.uuid4()),
            "cwd": str(work),
            "argv": [sys.executable, "-I", "-c", PROGRAM, mode],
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
        pg,
        "type => term.buffer.active.type === type && active.owner === 'self'",
        arg="normal" if logs else "alternate",
    )
    if mode == "history":
        await until(pg, "term.buffer.active.baseY > 0")
        await pg.mouse.move(720, 320)
        await pg.mouse.wheel(0, -540)
        await until(pg, "term.buffer.active.viewportY < term.buffer.active.baseY")
    await select_session(pg, quiet, host="studio")
    await until(pg, "[...terminalCache].length === 1 && active.owner === 'self'")
    if slow_probes:
        # Delay only the gateway RTT signal. PTY output and input stay on
        # loopback, so this measures policy response, not WAN performance.
        await pg.evaluate("""() => {
            const ws = active.socket, send = ws.send.bind(ws);
            ws.send = data => {
                if (typeof data === "string" && JSON.parse(data).type === "ping")
                    setTimeout(() => ws.readyState === 1 && send(data), 160);
                else send(data);
            };
        }""")
        await pg.locator("article.slowLink").wait_for(timeout=30000)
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
    if mode == "history":
        assert await pg.evaluate("[...terminalCache].length === 1")
        assert sum(lengths) > 900 * 1024
    else:
        assert await pg.evaluate("[...terminalCache].length === 0")
        limit = (512 if logs else 128) * 1024
        if slow_probes:
            assert limit // 4 <= sum(lengths) < limit
        else:
            assert limit <= sum(lengths) < limit + 128 * 1024
    if hold:
        assert await pg.evaluate("""() => {
            const target = terminalTabs[0].layout.target;
            return terminalCache.hasFrame(target) && !terminalCache.takeFrame({...target});
        }""")
        # Hold only the returning dial. No snapshot or access grant has
        # arrived when the first key is pressed.
        release = asyncio.Event()

        async def pause(ws):
            await asyncio.wait_for(release.wait(), 5)
            ws.connect_to_server()

        await pg.route_web_socket(re.compile(r"/api/studio/terminal\?"), pause)
    start = time.perf_counter()
    await tab_buttons(pg).first.click()
    if hold:
        assert await pg.evaluate("""() => {
            const c = active.root.querySelector('.parkedFrame');
            const badge = active.root.querySelector('.paneRecovery');
            if (term || !c?.clientWidth || c.width * c.height > 1e6 ||
                badge.hidden || badge.dataset.state !== 'syncing') return false;
            const pixels = c.getContext('2d').getImageData(0, 0, c.width, c.height);
            const colors = new Uint32Array(pixels.data.buffer);
            return colors.some(color => color !== colors[0]);
        }""")
        await pg.keyboard.press("x")
        release.set()
    await ready(pg, sid, False)
    await until(
        pg,
        """() => {
            const b = term.buffer.active;
            return Array.from({length: term.rows}, (_, i) => b.getLine(b.baseY + i)
              ?.translateToString()).some(line => line?.startsWith("Finished"));
        }""",
    )
    elapsed = (time.perf_counter() - start) * 1000
    assert not await pg.locator(".parkedFrame").count()
    assert await pg.evaluate("!terminalCache.hasFrame(terminalTabs[0].layout.target)")
    if not hold:
        print(f"return={elapsed:.0f} ms")
    await pg.keyboard.press("ArrowUp")
    await received(work, b"\x1bOA")
    await received(other, b"z" * len(samples))


async def main(mode, hold, slow_probes):
    async with (
        web_ade({}) as (root, _),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
        await browser.new_page(viewport={"width": 1440, "height": 900}) as pg,
    ):
        await exercise(pg, root, mode, hold, slow_probes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--logs", dest="mode", action="store_const", const="logs")
    choice.add_argument("--history", dest="mode", action="store_const", const="history")
    parser.add_argument("--hold", action="store_true")
    parser.add_argument("--slow-probes", action="store_true")
    args = parser.parse_args()
    if args.mode == "history" and args.hold:
        parser.error("The history viewer stays live and has no returning dial")
    asyncio.run(main(args.mode or "tui", args.hold, args.slow_probes))
