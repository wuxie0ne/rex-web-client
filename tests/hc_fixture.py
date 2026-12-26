"""Disposable herdr-core servers for the ADE transport and browser checks."""

import asyncio
import os
import secrets
import shutil
import tempfile
import unittest
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from tests.hc_client import HcClient


def core_binary():
    local = Path(__file__).resolve().parents[1] / "dist/ade-hc"
    if binary := os.getenv("HC_TEST_BIN"):
        return binary
    if os.access(local, os.X_OK):
        return local
    return shutil.which("ade-hc") or shutil.which("hc")


@asynccontextmanager
async def isolated_hc():
    binary = core_binary()
    if not binary:
        raise unittest.SkipTest("set HC_TEST_BIN to a herdr-core executable")
    # Keep the paths short enough for the holder's Unix socket. A custom
    # XDG_RUNTIME_DIR also keeps the daemon out of the systemd user manager.
    with tempfile.TemporaryDirectory(prefix="ade-hc-", dir="/tmp") as root:
        path = Path(root) / "hc.sock"
        env = {
            "HOME": root,
            "XDG_RUNTIME_DIR": root,
            "XDG_STATE_HOME": root,
            "XDG_CONFIG_HOME": root,
            "XDG_CACHE_HOME": root,
            "HC_SESSION": "test-" + secrets.token_hex(5),
            "HC_SOCKET": str(path),
            "SHELL": "/bin/sh",
            "PATH": os.environ["PATH"],
            "LANG": "C.UTF-8",
        }
        proc = await asyncio.create_subprocess_exec(
            os.path.abspath(binary),
            "serve",
            cwd=root,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(10):
                while not path.is_socket():
                    if proc.returncode is not None:
                        raise RuntimeError("disposable hc failed to start")
                    await asyncio.sleep(0.025)
            yield path
        finally:
            if proc.returncode is None:
                with suppress(OSError, RuntimeError, TimeoutError):
                    async with asyncio.timeout(5):
                        async with HcClient(path) as hc:
                            await hc.call("server.stop")
                        await proc.wait()
                if proc.returncode is None:
                    proc.terminate()
                await proc.wait()
