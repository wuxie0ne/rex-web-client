"""Exercise the gateway as a separate executable with private state and sockets."""

import asyncio
import atexit
import json
import os
import re
import subprocess
import tempfile
from contextlib import asynccontextmanager
from contextvars import ContextVar
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BINARY = os.getenv("PORTICO_TEST_GATEWAY", str(ROOT / "dist/portico"))
# A browser may be open at the same time as another fixture.
_active = ContextVar("gateway")


def origin():
    return _active.get()[0]


async def login_code():
    async with asyncio.timeout(3):
        reader, writer = await asyncio.open_unix_connection(_active.get()[1])
        try:
            return (await reader.readuntil(b"\n")).strip().decode()
        finally:
            writer.close()
            await writer.wait_closed()


@cache
def tls_gateway():
    # Compile the test-only DNS resolver once per runner. The CA, sockets,
    # process and state directory still belong to a single test.
    directory = tempfile.TemporaryDirectory(prefix="gateway-tls-")
    atexit.register(directory.cleanup)
    binary = Path(directory.name) / "portico"
    subprocess.run(
        ["go", "test", "-c", "-o", binary, "./cmd/portico"],
        cwd=ROOT / "server",
        check=True,
    )
    return binary


@asynccontextmanager
async def executable(state, config, broker, *, ca=None, probe=False):
    # Never fall back to discovering the user's default host or tailnet.
    assert config["ade_hosts"]
    path = broker.parent / "config.json"
    path.write_text(json.dumps(config))
    binary = Path(BINARY).resolve()
    env = {**os.environ, "HOME": str(broker.parent)}
    if ca is not None:
        binary = await asyncio.to_thread(tls_gateway)
        env["SSL_CERT_FILE"] = str(ca)
    # Only scenarios that inspect internal UI state override the app entry.
    # The protocol and asset suites must exercise the embedded release bundle.
    assets = ROOT / "dist" / "probe"
    if probe and not (assets / "app.bundle.js").is_file():
        raise RuntimeError("Missing browser probe. Run npm run build:probe first.")
    proc = await asyncio.create_subprocess_exec(
        str(binary),
        "serve",
        *(["--assets", str(assets)] if probe else []),
        "--config",
        str(path),
        "--state-dir",
        str(state),
        "--port",
        "0",
        "--login-socket",
        str(broker),
        env=env,
        cwd=broker.parent,
        stdout=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(10):
            url = (await proc.stdout.readline()).decode().strip()
        if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]*", url):
            raise RuntimeError("isolated gateway failed to start")
        yield url
        if proc.returncode is not None:
            raise RuntimeError("isolated gateway exited unexpectedly")
    finally:
        if proc.returncode is None:
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 8)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise


@asynccontextmanager
async def workspace(state, config, *, ca=None, probe=False):
    with tempfile.TemporaryDirectory(prefix="gateway-", dir="/tmp") as directory:
        broker = Path(directory) / "login.sock"
        async with executable(state, config, broker, ca=ca, probe=probe) as url:
            token = _active.set((url, broker))
            try:
                yield url
            finally:
                _active.reset(token)
