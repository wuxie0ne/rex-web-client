"""Measure the cost of the ADE relay, without a browser or external server."""

import asyncio
import statistics
import sys
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import ClientSession, WSMsgType

import server
from ade.hc import PAINT_END, HcClient
from tests.ade_fixture import ade_registry, host_at
from tests.hc_fixture import isolated_hc
from tests.isolated import workspace

PROGRAM = r"""
import os, tty
tty.setraw(0)
burst = (b'x' * 78 + b'\r\n') * 13107 + b'END!'
os.write(1, b'READY')
while key := os.read(0, 1):
    os.write(1, burst if key == b'~' else key)
"""
BURST = (b"x" * 78 + b"\r\n") * 13107 + b"END!"


async def wait_ready(hc, tid):
    rows = (await hc.call("terminal.list", all=True))["terminals"]
    address = next(r["address"] for r in rows if r["labels"]["ade.id"] == tid)
    while "READY" not in (await hc.call("terminal.read", terminal=address))["text"]:
        await asyncio.sleep(0.01)
    return address


@asynccontextmanager
async def direct(hc, address):
    stream = await hc.attach(address, 100, 30)

    async def read():
        kind, data = await anext(stream)
        assert kind == "data"
        return data

    try:
        paint = bytearray()
        while not PAINT_END.search(paint):
            paint.extend(await read())
        yield stream.write, read
    finally:
        await stream.close()


@asynccontextmanager
async def relayed(url, tid, *, compress=0, initial_write=False):
    target = {"host": "studio", "session_id": "term:" + tid, "block_id": tid}
    params = {"session_id": target["session_id"], "block_id": tid}
    if initial_write:
        params["write"] = tid
    async with (
        ClientSession() as client,
        client.ws_connect(
            url + "/api/studio/terminal",
            params=params,
            headers={"Origin": url, "Cookie": "rwp=probe"},
            compress=compress,
        ) as ws,
    ):

        async def wait(name):
            async for frame in ws:
                if frame.type == WSMsgType.TEXT and frame.json()["type"] == name:
                    return frame.json()
            raise ConnectionError("closed during attach")

        async def send(key):
            await ws.send_json({"type": "input", "data": key.decode()})

        async def read():
            async for frame in ws:
                if frame.type == WSMsgType.BINARY:
                    assert frame.data[:1] == b"D"
                    return frame.data[1:]
            raise ConnectionError("closed before echo")

        assert (await wait("ready"))["writable"] is initial_write
        if not initial_write:
            await ws.send_json(
                {"type": "access", "enabled": True, "epoch": 0, "target": target}
            )
            assert (await wait("access"))["writable"]
        await ws.send_json({"type": "fit", "cols": 100, "rows": 30})
        assert (await wait("owner"))["value"] == "self"
        yield send, read


async def measure(send, read):
    samples = []
    for i in range(220):
        start = time.perf_counter()
        await send(b"Z")
        assert await read() == b"Z"
        if i >= 20:
            samples.append((time.perf_counter() - start) * 1000)
    start = time.perf_counter()
    cpu = time.process_time()
    await send(b"~")
    data = bytearray()
    frames = 0
    while len(data) < len(BURST):
        frames += 1
        data.extend(await read())
    elapsed = time.perf_counter() - start
    cpu = time.process_time() - cpu
    assert data == BURST
    return samples, len(data) / 2**20 / elapsed, cpu * 1000, frames


async def compare(root, path, registry, url):
    endpoint = registry.ade["studio"]
    server.sessions["probe"] = time.monotonic() + 120
    results = {"direct": [], "relay": []}
    for trial in range(9):
        for kind in reversed(results) if trial % 2 else results:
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
                address = await wait_ready(hc, tid)
                connection = (
                    direct(hc, address) if kind == "direct" else relayed(url, tid)
                )
                async with connection as (send, read):
                    results[kind].append(await measure(send, read))
            await endpoint.request(
                "terminals",
                {
                    "action": "destroy",
                    "id": tid,
                    "expected": terminal["label"],
                    "confirm": terminal["label"],
                },
            )

    for kind, runs in results.items():
        samples = [sample for series, *_ in runs for sample in series]
        p50 = statistics.median(samples)
        p95 = statistics.quantiles(samples, n=100)[94]
        rate = statistics.median(rate for _, rate, _, _ in runs)
        cpu = statistics.median(cpu for _, _, cpu, _ in runs)
        frames = statistics.median(n for _, _, _, n in runs)
        print(
            f"{kind} n={len(samples)} p50={p50:.3f} ms p95={p95:.3f} ms "
            f"burst={rate:.2f} MiB/s frames={frames} Python CPU={cpu:.2f} ms"
        )


async def main():
    with tempfile.TemporaryDirectory(prefix="ade-probe-", dir="/tmp") as tmp:
        root = Path(tmp)
        async with isolated_hc() as path, host_at(root, path) as socket:
            registry = ade_registry(root, socket)
            async with workspace(registry) as url, asyncio.timeout(90):
                await compare(root, path, registry, url)


if __name__ == "__main__":
    asyncio.run(main())
