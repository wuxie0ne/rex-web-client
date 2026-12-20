import argparse
import asyncio
import secrets
import subprocess
import time

from rexapi import TERM, Rex, attach, frames


def cli(path, *args):
    return subprocess.check_output(
        ["rex", "--autostart=false", "-S", "unix://" + path, *args], text=True
    ).strip()


async def check(path, target, writable=False):
    start = time.monotonic()
    async with Rex(path) as r, asyncio.timeout(25):
        sessions = (await r.call("session.list"))["sessions"]
        sid = next(
            s["session_id"] for s in sessions if target in (s["label"], s["session_id"])
        )
        ref = await attach(r, sid)
        events = frames(r, ref)
        _, size = await anext(events)
        _, snap = await anext(events)
        print(
            target,
            len(snap),
            "bytes",
            size["cols"],
            size["rows"],
            round(1000 * (time.monotonic() - start)),
            "ms",
        )
        if writable:
            await r.call(TERM + ".resize", **ref, args={"columns": 93, "rows": 27})
            async for kind, event in events:
                if kind == "resize" and (event["cols"], event["rows"]) == (93, 27):
                    break
            marker = secrets.token_hex(6)
            start = time.monotonic()
            await r.call(TERM + ".write", **ref, args={"data": marker})
            out = b""
            async for kind, event in events:
                if kind == "output":
                    out += event
                    if marker.encode() in out:
                        print("echo", round(1000 * (time.monotonic() - start)), "ms")
                        break
        await events.aclose()
        return ref


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("path")
    p.add_argument("label")
    p.add_argument("--temporary", action="store_true")
    a = p.parse_args()
    await check(a.path, a.label)
    if a.temporary:
        sid = cli(
            a.path, "new", "probe-" + secrets.token_hex(5), "--shell=none", "--", "cat"
        )
        try:
            first = await check(a.path, sid, True)
            if first != await check(a.path, sid):
                raise ValueError("changed route")
        finally:
            cli(a.path, "kill", sid)


if __name__ == "__main__":
    asyncio.run(main())
