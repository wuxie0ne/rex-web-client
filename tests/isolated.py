"""Disposable Rex fixtures and desktop and touch workflows for two local hosts."""

import asyncio
import os
import tempfile
from contextlib import asynccontextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

import server
from machines import Machines
from probe import cli
from tests.https_live_test import browser_env


@asynccontextmanager
async def daemon(root):
    root.mkdir(exist_ok=True)
    sock = root / "test.sock"
    config = root / "init.lua"
    config.touch()
    (root / "home").mkdir()
    process = await asyncio.create_subprocess_exec(
        "rex",
        "server",
        "run",
        "--listen",
        "unix://" + str(sock),
        "--state-dir",
        str(root / "state"),
        "--restore=false",
        "--config",
        str(config),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(root / "home"),
            "SHELL": "/bin/bash",
            "LANG": "C.UTF-8",
        },
    )
    try:
        async with asyncio.timeout(10):
            while not sock.is_socket():
                if process.returncode is not None:
                    raise RuntimeError("disposable Rex server failed")
                await asyncio.sleep(0.05)
        yield str(sock)
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()


@asynccontextmanager
async def workspace(registry):
    with patch.multiple(
        server,
        codes={},
        sessions={},
        streams={},
        reconnects={},
        secure=False,
        cookie="rwp",
    ):
        with redirect_stdout(None):
            app = TestServer(server.make_app([], registry=registry), shutdown_timeout=1)
            await app.start_server()
        try:
            with patch.object(server, "origin", str(app.make_url("/")).rstrip("/")):
                yield server.origin
        finally:
            await app.close()


@asynccontextmanager
async def sandbox(root):
    async with daemon(root) as sock:
        registry = Machines(
            {"local_socket": sock, "ssh_targets": [], "labels": {"local": "Studio"}},
            root / "machines.json",
        )
        async with workspace(registry):
            yield sock


@asynccontextmanager
async def display_workspace():
    """Use a single private C host if requested, or the legacy dual-host setup."""
    from tests.e2e import probe_sockets

    with tempfile.TemporaryDirectory(prefix="rex-display-") as tmp:
        socket = os.environ.get("REX_TEST_SOCKET")
        registry = None
        if socket:
            registry = Machines(
                {"local_id": "C", "local_socket": socket, "ssh_targets": []},
                Path(tmp) / "machines.json",
            )
        else:
            socket = probe_sockets["C"]
        async with workspace(registry) as url, async_playwright() as p:
            browser = await p.chromium.launch(env=browser_env())
            try:
                yield browser, url, socket
            finally:
                await browser.close()


async def main():
    from tests import mobile_e2e, workspace_e2e

    with tempfile.TemporaryDirectory(prefix="rex-pair-") as folder:
        root = Path(folder)
        async with (
            daemon(root / "B") as local,
            daemon(root / "C") as remote,
            async_playwright() as p,
        ):
            sockets = {"B": local, "C": remote}

            class LocalPair(Machines):
                async def path(self, h):
                    return sockets[h]

                def alias(self, h):
                    # Both fixtures share the local file backend.
                    assert h in sockets

            registry = LocalPair(
                {
                    "local_id": "B",
                    "local_socket": local,
                    "labels": {"B": "Studio", "C": "Build"},
                    "initial_ssh": {"C": "fixture"},
                    "ssh_targets": ["fixture"],
                },
                root / "machines.json",
            )
            browser = await p.chromium.launch(env=browser_env())
            try:
                sid = cli(remote, "new", "mobile", "--shell=none", "--", "cat")
                async with workspace(registry) as url:
                    await workspace_e2e.test(browser, url, sockets)
                reported = cli(
                    local,
                    "new",
                    "status",
                    "--shell=none",
                    "--",
                    "sh",
                    "-c",
                    r"printf '\033]7501;state=blocked:kind=permission:app=fixture:progress=37\033\\'; exec cat",
                )
                async with workspace(registry) as url:
                    with patch.object(mobile_e2e, "url", url):
                        pg = await mobile_e2e.open_test(browser, sid)
                        await mobile_e2e.check(pg)
                        await mobile_e2e.dashboard(browser, pg, sid, reported)
                        await pg.close()
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
