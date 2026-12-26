"""Compare terminal echo on a rate-limited loopback link."""

import argparse
import asyncio
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from tests.ade_fixture import host_at, studio_workspace
from tests.ade_latency import relayed, wait_ready
from tests.hc_client import HcClient
from tests.hc_fixture import isolated_hc
from tests.host_client import HostClient

LOG = r"""b''.join(
    f'\033[32m{n:06d}\033[0m src/component{n%73}/index.ts: test completed in {n%103} ms\r\n'.encode()
    for n in range(4096)
)"""
PROGRAM = f"""
import os, tty
tty.setraw(0)
data = {LOG}
os.write(1, b'READY')
while key := os.read(0, 1):
    os.write(1, data if key == b'~' else key)
"""


class Link:
    def __init__(self, url, slowdown=False):
        self.port = urlsplit(url).port
        self.received = 0
        self.slowdown = slowdown
        self.until = 0

    def burst(self):
        if self.slowdown:
            self.until = asyncio.get_running_loop().time() + 0.5

    async def proxy(self, reader, writer):
        upstream, gateway = await asyncio.open_connection("127.0.0.1", self.port)
        await asyncio.gather(
            self.forward(reader, gateway, False), self.forward(upstream, writer, True)
        )

    async def forward(self, reader, writer, downstream):
        # Keep propagation separate from serialization and never overtake a
        # delayed chunk when propagation drops back to 60 ms.
        loop = asyncio.get_running_loop()
        end = delivery = 0
        while data := await reader.read(4096):
            now = loop.time()
            end = max(now, end)
            if downstream:
                self.received += len(data)
                slow = min(len(data), max(0, self.until - end) * 62500)
                end += slow / 62500 + (len(data) - slow) / 250000
            # call_at does not guarantee FIFO for equal timestamps.
            delivery = max(
                delivery + 1e-9, end + (0.120 if now < self.until else 0.060)
            )
            loop.call_at(delivery, writer.write, data)
        loop.call_at(delivery + 0.001, writer.close)


async def measure(link, url, tid, compress):
    if compress:
        for _ in range(4):
            start = time.perf_counter()
            before = link.received
            async with relayed(url, tid, compress=compress):
                ms = (time.perf_counter() - start) * 1000
                print(
                    f"deflate={compress} through fit={ms:.1f} ms bytes={link.received - before}"
                )
    idle = []
    async with relayed(url, tid, compress=compress) as (send, read):
        for i in range(12):
            busy = i >= 10
            if busy:
                before = link.received
                cpu = time.process_time()
                link.burst()
                await send(b"~")
            start = time.perf_counter()
            await send(b"Z")
            data = bytearray()
            while not data.endswith(b"Z"):
                data.extend(await read())
            elapsed = (time.perf_counter() - start) * 1000
            if busy:
                cost = (time.process_time() - cpu) * 1000
                assert len(data) == 273582
                print(
                    f"deflate={compress} idle={statistics.median(idle):.2f} ms "
                    f"busy={elapsed:.2f} ms bytes={link.received - before} Python CPU={cost:.2f} ms"
                )
            elif i:
                assert data == b"Z"
                idle.append(elapsed)


class BrowserLink(Link):
    """Route Chromium through the proxy without changing Host, Origin or CSP."""

    stream = None

    async def proxy(self, reader, writer):
        line = await reader.readline()
        if not line:
            writer.close()
            return
        upstream, gateway = await asyncio.open_connection("127.0.0.1", self.port)
        gateway.write(line)
        if line.startswith(b"GET /api/studio/terminal?"):
            self.stream = writer
            forward = self.forward
        else:
            forward = self.direct
        try:
            await asyncio.gather(
                forward(reader, gateway, False), forward(upstream, writer, True)
            )
        except ConnectionError:
            writer.close()
            gateway.close()

    @staticmethod
    async def direct(reader, writer, downstream):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        writer.close()


async def key_echo(pg, link, key, busy=False):
    # Start at DOM keydown, then allow one paint opportunity after Ghostty
    # renders the exact expected cursor line. This excludes display scanout.
    await pg.evaluate(
        """([key, busy]) => {
        term.focus();
        window.echo = new Promise(resolve => {
            const start = event => {
                if (event.key !== key) return;
                document.removeEventListener("keydown", start, true);
                const t = performance.now();
                const observer = term.onRender(() => {
                    const b = term.buffer.active;
                    const line = b.getLine(b.baseY + b.cursorY)?.translateToString(true);
                    if (b.viewportY !== b.baseY || !line?.endsWith(key)) return;
                    if (busy && (line !== key || !b.getLine(b.baseY + b.cursorY - 1)
                        ?.translateToString(true).startsWith("004095 "))) return;
                    observer.dispose();
                    requestAnimationFrame(() => resolve(performance.now() - t));
                });
            };
            document.addEventListener("keydown", start, true);
        });
    }""",
        [key, busy],
    )
    if busy:
        link.burst()
        await pg.keyboard.press("~")
    await pg.keyboard.press(key)
    async with asyncio.timeout(8):
        return await pg.evaluate("window.echo")


async def browser_measure(link, origin, tid):
    from playwright.async_api import async_playwright

    from tests.ui import browser_env, ready, select_session, sign_in, until

    target = f"127.0.0.1:{link.port}"
    rule = f"--host-resolver-rules=MAP {target} {urlsplit(origin).netloc}"
    sid = "term:" + tid
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env(), args=[rule]) as browser,
        await browser.new_page() as pg,
    ):
        await sign_in(pg, "en")
        await select_session(pg, sid)
        await until(pg, "term.engine === 'ghostty' && active.owner === 'self'")
        assert link.stream is not None
        cdp = await pg.context.new_cdp_session(pg)
        await cdp.send("Performance.enable")

        async def task_ms():
            metrics = (await cdp.send("Performance.getMetrics"))["metrics"]
            return (
                next(m["value"] for m in metrics if m["name"] == "TaskDuration") * 1000
            )

        idle = [await key_echo(pg, link, k) for k in "abcdefghij"]
        for key in "xy":
            before = link.received
            start_task = await task_ms()
            busy = await key_echo(pg, link, key, True)
            work = await task_ms() - start_task
            peak = await pg.evaluate("active.traffic?.peak")
            print(
                f"Chromium idle={statistics.median(idle[1:]):.2f} ms "
                f"busy={busy:.2f} ms bytes={link.received - before} "
                f"task={work:.2f} ms peak pending output={peak} B",
                flush=True,
            )
        stream = link.stream
        start = time.perf_counter()
        stream.transport.abort()
        async with asyncio.timeout(10):
            while link.stream is stream:
                await asyncio.sleep(0.005)
        await ready(pg, sid, False)
        writable = time.perf_counter()
        await key_echo(pg, link, "z")
        through_echo = time.perf_counter()
        recovery = await pg.evaluate("active.traffic?.lastRecovery")
        print(
            f"Chromium reconnect writable={(writable - start) * 1000:.2f} ms "
            f"through echo={(through_echo - start) * 1000:.2f} ms "
            f"browser close to ready={recovery} ms",
            flush=True,
        )


async def compare(root, path, endpoint, url, args):
    link = (BrowserLink if args.browser else Link)(url, args.slowdown)
    async with await asyncio.start_server(link.proxy, "127.0.0.1", 0) as gate:
        origin = f"http://127.0.0.1:{gate.sockets[0].getsockname()[1]}"
        for compress in (None,) if args.browser else (0, 15, 15, 0):
            terminal = await endpoint.request(
                "terminals",
                {
                    "action": "create",
                    "key": str(uuid.uuid4()),
                    "argv": [sys.executable, "-I", "-c", PROGRAM],
                    "cwd": str(root),
                },
            )
            tid = terminal["id"]
            async with HcClient(path) as hc:
                await wait_ready(hc, tid)
            if compress is None:
                await browser_measure(link, origin, tid)
            else:
                await measure(link, origin, tid, compress)
            label = terminal["label"]
            await endpoint.request(
                "terminals",
                {
                    "action": "destroy",
                    "id": tid,
                    "expected": label,
                    "confirm": label,
                },
            )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--slowdown",
        action="store_true",
        help="simulate a 500 ms slowdown at each log burst",
    )
    parser.add_argument(
        "--browser",
        action="store_true",
        help="measure Chromium key echo and reconnect instead of aiohttp",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        async with isolated_hc() as path, host_at(root, path) as socket:
            endpoint = HostClient(socket)
            async with (
                studio_workspace(root, socket, probe=args.browser) as url,
                asyncio.timeout(60),
            ):
                await compare(root, path, endpoint, url, args)


if __name__ == "__main__":
    asyncio.run(main())
