"""Exercise the gateway as a separate executable with private state and sockets."""

import asyncio
import json
import os
import re
import tempfile
from contextlib import asynccontextmanager
from contextvars import ContextVar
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


@asynccontextmanager
async def reference(state, config, broker):
    """Run the previous implementation when comparing the same workload."""
    from unittest.mock import patch

    from aiohttp.test_utils import TestServer

    import server
    from machines import Machines

    registry = Machines(
        config,
        state / "machines.json",
        allow_pairing=bool(config.get("ade_pair_targets")),
    )

    app = TestServer(
        server.make_app(service=True, registry=registry), shutdown_timeout=1
    )
    with patch("local_login.ADDRESS", str(broker)):
        await app.start_server()
    try:
        url = str(app.make_url("/")).rstrip("/")
        app.app[server.LOGINS].origin = url
        yield url
    finally:
        await app.close()


@asynccontextmanager
async def executable(state, config, broker, *, ca=None):
    # Never fall back to discovering the user's default host or tailnet.
    assert config["ade_hosts"]
    path = broker.parent / "config.json"
    path.write_text(json.dumps(config))
    binary = Path(BINARY).resolve()
    env = {**os.environ, "HOME": str(broker.parent)}
    if ca is not None:
        # Use the same command with a test-only resolver for rex.lab.test.
        # No hosts-file changes, upstream DNS or global CA installation.
        binary = broker.parent / "tls-gateway"
        build = await asyncio.create_subprocess_exec(
            "go",
            "test",
            "-c",
            "-o",
            str(binary),
            "./cmd/portico",
            cwd=ROOT / "server",
        )
        if await build.wait():
            raise RuntimeError("failed to compile the TLS gateway fixture")
        env["SSL_CERT_FILE"] = str(ca)
    proc = await asyncio.create_subprocess_exec(
        str(binary),
        "serve",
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
async def workspace(state, config, *, ca=None):
    with tempfile.TemporaryDirectory(prefix="gateway-", dir="/tmp") as directory:
        broker = Path(directory) / "login.sock"
        gateway = (
            reference(state, config, broker)
            if BINARY == "python"
            else executable(state, config, broker, ca=ca)
        )
        async with gateway as url:
            token = _active.set((url, broker))
            try:
                yield url
            finally:
                _active.reset(token)
