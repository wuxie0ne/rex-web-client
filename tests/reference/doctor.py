"""Compatibility and identity checks for the selected gateway's hosts."""

import argparse
import asyncio

from aiohttp import web

from machines import Machines
from server import read_config


async def check(machines, h):
    if h in machines.ade:
        try:
            async with asyncio.timeout(15):
                result = await machines.check({"id": h})
            print(
                h,
                "ADE Server",
                result["server_version"],
                result["arch"],
                "protocol",
                result["revision"],
                "herdr-core",
                result["version"],
                "OK",
            )
            return True
        except (web.HTTPException, TimeoutError):
            print(h, "ADE host unavailable. Check the private connection and core.")
            return False


async def main(machines):
    try:
        checks = [check(machines, h) for h in machines.rows if machines.available(h)]
        if not all(await asyncio.gather(*checks)):
            raise SystemExit(1)
    finally:
        await machines.cleanup(None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    asyncio.run(main(Machines.gateway(read_config())))
