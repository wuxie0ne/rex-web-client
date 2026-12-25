"""Compare terminal echo on a fixed-delay, rate-limited loopback link."""

import asyncio
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import server
from ade.hc import HcClient
from tests.ade_fixture import ade_registry, host_at
from tests.ade_latency import relayed, wait_ready
from tests.hc_fixture import isolated_hc
from tests.isolated import workspace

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
    def __init__(self, url):
        self.port = urlsplit(url).port
        self.received = 0

    async def proxy(self, reader, writer):
        upstream, gateway = await asyncio.open_connection("127.0.0.1", self.port)
        await asyncio.gather(
            self.forward(reader, gateway, False), self.forward(upstream, writer, True)
        )

    async def forward(self, reader, writer, downstream):
        # Pipeline chunks so propagation costs 60 ms per direction, once.
        loop = asyncio.get_running_loop()
        end = 0
        while data := await reader.read(4096):
            end = max(loop.time(), end)
            if downstream:
                self.received += len(data)
                end += len(data) / 250000
            loop.call_at(end + 0.060, writer.write, data)
        loop.call_at(end + 0.061, writer.close)


async def measure(link, url, tid, compress):
    idle = []
    async with relayed(url, tid, compress=compress) as (send, read):
        for i in range(12):
            busy = i >= 10
            if busy:
                before = link.received
                cpu = time.process_time()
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
                    f"busy={elapsed:.2f} ms bytes={link.received - before} CPU={cost:.2f} ms"
                )
            elif i:
                assert data == b"Z"
                idle.append(elapsed)


async def compare(root, path, endpoint, url):
    server.sessions["probe"] = time.monotonic() + 120
    link = Link(url)
    async with await asyncio.start_server(link.proxy, "127.0.0.1", 0) as gate:
        origin = f"http://127.0.0.1:{gate.sockets[0].getsockname()[1]}"
        with patch.object(server, "origin", origin):
            for compress in (0, 15, 15, 0):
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
                if compress:
                    for write in (False, True, True, False):
                        start = time.perf_counter()
                        before = link.received
                        async with relayed(
                            origin, tid, compress=compress, initial_write=write
                        ):
                            ms = (time.perf_counter() - start) * 1000
                            print(
                                f"initial_write={write} through fit={ms:.1f} ms bytes={link.received - before}"
                            )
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
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        async with isolated_hc() as path, host_at(root, path) as socket:
            registry = ade_registry(root, socket)
            async with workspace(registry) as url, asyncio.timeout(60):
                await compare(root, path, registry.ade["studio"], url)


if __name__ == "__main__":
    asyncio.run(main())
