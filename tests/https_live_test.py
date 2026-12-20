"""Run the Chromium suite against an explicitly selected HTTPS machine, without SSH."""

import argparse
import asyncio
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright

import server
from machines import Machines
from rexapi import TERM, Rex, attach
from tests.https_e2e import exercise

# The child owns the directory. Exiting on newline removes its files before
# Rex closes the disposable session. A hangup also runs the cleanup.
CHILD = """
import os, pathlib, signal, sys, tempfile
signal.signal(signal.SIGHUP, lambda *_: sys.exit())
with tempfile.TemporaryDirectory(dir="/var/tmp",prefix="rex-live-") as root:
    (pathlib.Path(root)/"nonce").write_text(sys.argv[1])
    os.chdir(root)
    sys.stdin.readline()
"""


def browser_env():
    env = os.environ.copy()
    runtime = Path.home() / ".local/share/rex-web/playwright"
    if (runtime / "lib").is_dir():
        env["LD_LIBRARY_PATH"] = str(runtime / "lib")
        env["FONTCONFIG_FILE"] = str(runtime / "fonts.conf")
    return env


async def exists(endpoint, sid):
    async with Rex(endpoint) as r:
        return any(
            row["session_id"] == sid
            for row in (await r.call("session.list")).get("sessions") or []
        )


async def cleanup(endpoint, sid):
    if not await exists(endpoint, sid):
        return
    try:
        async with Rex(endpoint) as r:
            ref = await attach(r, sid)
            await r.call(TERM + ".write", **ref, args={"data": "\n"})
            for _ in range(15):
                await asyncio.sleep(0.2)
                if not await exists(endpoint, sid):
                    return
    finally:
        if await exists(endpoint, sid):
            await asyncio.to_thread(
                subprocess.run, ["rex", "-S", endpoint.origin, "kill", sid], check=True
            )
        if await exists(endpoint, sid):
            raise RuntimeError(f"Test session still present: {sid}")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="Configured HTTPS machine ID")
    h = parser.parse_args().host
    machines = Machines(server.config)
    if not machines.available(h) or "url" not in machines.rows[h]:
        raise SystemExit("Select an enabled Rex HTTPS machine ID.")
    endpoint = await machines.path(h)
    async with Rex(endpoint) as r:
        status = await r.call("server.status")
        print(
            h,
            "API",
            status["api_revision"],
            "allow_tailnet_members",
            status.get("tailscale", {}).get("allow_tailnet_members"),
        )
    with tempfile.TemporaryDirectory() as tmp:
        async with async_playwright() as p:
            browser = await p.chromium.launch(env=browser_env())
            token = secrets.token_hex(24)
            sid = (
                await asyncio.to_thread(
                    subprocess.check_output,
                    [
                        "rex",
                        "-S",
                        endpoint.origin,
                        "new",
                        "rex-web-test-" + secrets.token_hex(6),
                        "--shell=none",
                        "--",
                        "python3",
                        "-c",
                        CHILD,
                        token,
                    ],
                    text=True,
                )
            ).strip()
            print("Temporary session", sid, flush=True)
            try:
                async with Rex(endpoint) as r:
                    ref = await attach(r, sid)
                    # Obtain the test directory from the actual process, via Rex.
                    async with asyncio.timeout(10):
                        while True:
                            proc = await r.call(TERM + ".process", **ref, args={})
                            root = (proc.get("child") or {}).get("cwd", "")
                            if root.startswith("/var/tmp/rex-live-"):
                                break
                            await asyncio.sleep(0.15)
                await exercise(
                    browser, Path(tmp), endpoint.origin, [], sid, (root, token.encode())
                )
            finally:
                await cleanup(endpoint, sid)
                print("Test session removed", sid, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
