"""Compare two ways to open the same warm, isolated Rex terminal."""

import asyncio
import gc
import math
import os
import statistics
import tempfile
import time
import tracemalloc
from contextlib import aclosing
from pathlib import Path

from probe import cli
from rexapi import TERM, Rex, attach, frames
from tests.isolated import daemon


class TimedRex(Rex):
    delay = 0

    async def call(self, method, **payload):
        if self.delay:
            await asyncio.sleep(self.delay)
        return await super().call(method, **payload)


async def sample(path, ref, bootstrap, delay):
    start = time.perf_counter()
    async with asyncio.timeout(5), TimedRex(path) as r:
        r.delay = delay
        await attach(r, ref["session_id"], ref["block_id"], issue_ticket=bootstrap)
        async with aclosing(frames(r, ref)) as events:
            async for kind, _ in events:
                if kind == "snapshot":
                    break
            attached = time.perf_counter()
            calls = r.num
            await r.call(TERM + ".write", **ref, args={"data": "x"})
            async for kind, data in events:
                if kind == "output" and b"!" in data:
                    break
            echoed = time.perf_counter()
    return calls, (attached - start) * 1000, (echoed - attached) * 1000


def summary(values):
    med = statistics.median(values)
    p95 = sorted(values)[math.ceil(0.95 * len(values)) - 1]
    return f"{med:.2f}/{p95:.2f}"


async def measure(path, ref):
    for delay in (0, 0.03):
        samples = {True: [], False: []}
        for i in range(44):
            for enabled in [bool(i % 2), not i % 2]:
                data = await sample(path, ref, enabled, delay)
                if i >= 4:
                    samples[enabled].append(data)
        for mode, values in samples.items():
            calls, first, key = zip(*values)
            print(
                f"bootstrap={mode} delay={delay * 1000:g}ms RPCs={set(calls)} snapshot={summary(first)}ms key={summary(key)}ms"
            )
    for mode in [False, True]:
        peaks = []
        for _ in range(12):
            gc.collect()
            tracemalloc.start()
            try:
                await sample(path, ref, mode, 0)
                peaks.append(tracemalloc.get_traced_memory()[1] / 1024)
            finally:
                tracemalloc.stop()
        print(
            f"bootstrap={mode} median peak Python allocation={statistics.median(peaks):.1f} KiB"
        )


async def main():
    with tempfile.TemporaryDirectory(prefix="rex-attach-") as folder:
        root = Path(folder)
        ready = root / "ready"
        async with daemon(root) as sock:
            sid = cli(
                sock,
                "new",
                "probe",
                "--shell=none",
                "--",
                "/usr/bin/python3",
                "-c",
                "import os,tty,sys;tty.setraw(0);open(sys.argv[1],'w').close()\n"
                "while os.read(0,1): os.write(1,b'\\r!')",
                os.fspath(ready),
            )
            async with asyncio.timeout(5):
                while not ready.exists():
                    await asyncio.sleep(0.01)
            async with Rex(sock) as rex:
                ref = await attach(rex, sid)
            await measure(sock, ref)


if __name__ == "__main__":
    asyncio.run(main())
