"""Start a standalone ADE gateway and host in a private temporary directory."""

import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web

from ade.host import make_host
from machines import Machines
from tests.hc_fixture import isolated_hc
from tests.isolated import workspace


def echo_profiles():
    return {
        "Echo": [
            sys.executable,
            "-I",
            str(Path(__file__).with_name("fake_acp.py").resolve()),
        ]
    }


@asynccontextmanager
async def host_at(root, hc, profiles=None, token=None, *, remote=False, git_bin="git"):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    runner = web.AppRunner(
        make_host(
            root,
            hc,
            profiles if profiles is not None else echo_profiles(),
            token,
            remote=remote,
            git_bin=git_bin,
        ),
        access_log=None,
        shutdown_timeout=2,
    )
    await runner.setup()
    try:
        socket = root / "host.sock"
        await web.UnixSite(runner, str(socket)).start()
        if remote:
            await web.UnixSite(runner, str(root / "remote.sock")).start()
        yield socket
    finally:
        await runner.cleanup()


def ade_registry(root, socket):
    return Machines(
        {
            "rex_local": False,
            "ade_hosts": {"studio": {"socket": str(socket), "label": "Studio"}},
        },
        root / "machines.json",
    )


@asynccontextmanager
async def web_ade(profiles=None):
    with tempfile.TemporaryDirectory(prefix="ade-web-", dir="/tmp") as tmp:
        root = Path(tmp)
        async with (
            isolated_hc() as hc,
            host_at(root, hc, profiles) as socket,
            workspace(ade_registry(root, socket)) as url,
        ):
            yield root, url


@asynccontextmanager
async def paired_ade():
    """Two isolated ADE hosts behind the same authenticated web gateway."""
    with tempfile.TemporaryDirectory(prefix="ade-pair-", dir="/tmp") as tmp:
        root = Path(tmp)
        async with (
            isolated_hc() as left,
            isolated_hc() as right,
            host_at(root / "left", left) as studio,
            host_at(root / "right", right) as build,
        ):
            registry = Machines(
                {
                    "rex_local": False,
                    "ade_hosts": {
                        "studio": {"socket": str(studio), "label": "Studio"},
                        "build": {"socket": str(build), "label": "Build"},
                    },
                },
                root / "machines.json",
            )
            async with workspace(registry) as url:
                yield root, url
