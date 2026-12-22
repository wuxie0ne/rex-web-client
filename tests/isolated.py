"""Disposable Rex fixtures and desktop and touch workflows for two local hosts."""

import asyncio
import os
import tempfile
from contextlib import asynccontextmanager, nullcontext, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

import server
from machines import Machines
from probe import cli
from tests.ui import browser_env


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
            {"local_socket": sock, "labels": {"local": "Studio"}},
            root / "machines.json",
        )
        async with workspace(registry):
            yield sock


async def run_scenarios(cases, run, engine="chromium"):
    """Reuse the browser process, giving each scenario a private server and files."""
    async with (
        async_playwright() as p,
        await getattr(p, engine).launch(
            env=browser_env() if engine == "chromium" else None
        ) as browser,
    ):
        for case in cases:
            print(f"Checking {case}", flush=True)
            with tempfile.TemporaryDirectory(prefix="rex-ui-") as directory:
                root = Path(directory)
                async with sandbox(root) as sock:
                    await run(case, browser, root, sock)


@asynccontextmanager
async def display_workspace():
    """Use the runner's private socket or start a disposable daemon."""
    with tempfile.TemporaryDirectory(prefix="rex-display-") as tmp:
        root = Path(tmp)
        socket = os.environ.get("REX_TEST_SOCKET")
        async with nullcontext(socket) if socket else daemon(root) as sock:
            registry = Machines(
                {"local_id": "C", "local_socket": sock}, root / "machines.json"
            )
            async with (
                workspace(registry) as url,
                async_playwright() as p,
                await p.chromium.launch(env=browser_env()) as browser,
            ):
                yield browser, url, sock


async def main():
    from tests.https_e2e import tls_fixture
    from tests.local_checks import CROSS_HOST, DESKTOP, MOBILE, PAIR, scenarios

    cases = scenarios(PAIR).cases

    with tempfile.TemporaryDirectory(prefix="rex-pair-") as folder:
        root = Path(folder)
        async with (
            daemon(root / "B") as local,
            daemon(root / "C") as remote,
            tls_fixture(root, remote) as (endpoint, _),
            async_playwright() as p,
        ):
            sockets = {"B": local, "C": remote}

            registry = Machines(
                {
                    "local_id": "B",
                    "local_socket": local,
                    "labels": {"B": "Studio"},
                    "https_targets": [endpoint],
                },
                root / "machines.json",
            )
            registry.rows["C"] = {
                "url": endpoint,
                "label": "Build",
                "enabled": True,
                "color": "teal",
                "icon": "remote",
            }
            browser = await p.chromium.launch(env=browser_env())
            try:
                desktop = [case for case in cases if case in DESKTOP]
                if desktop:
                    from tests import workspace_e2e

                    cli(remote, "new", "existing", "--shell=none", "--", "cat")
                    for case in desktop:
                        registry.state = root / case / "machines.json"
                        async with workspace(registry) as url:
                            await workspace_e2e.test(browser, url, sockets, [case])
                mobile = [case for case in cases if case in MOBILE]
                if mobile:
                    from tests import mobile_e2e

                    for case in mobile:
                        registry.state = root / case / "machines.json"
                        async with workspace(registry):
                            await mobile_e2e.test(browser, sockets, [case])
                for case in CROSS_HOST:
                    if case not in cases:
                        continue
                    from tests import verification_e2e

                    registry.state = root / case / "machines.json"
                    async with workspace(registry):
                        await getattr(verification_e2e, case)(
                            browser, sockets, registry.state.parent
                        )
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
