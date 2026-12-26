"""Start a standalone ADE gateway and host in a private temporary directory."""

import asyncio
import json
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from ade.endpoint import Endpoint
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
    config = {
        "state_dir": str(root),
        "hc_socket": str(hc),
        "agent_profiles": profiles if profiles is not None else echo_profiles(),
    }
    if git_bin != "git":
        config["git_bin"] = str(git_bin)
    binary = Path(__file__).resolve().parents[1] / "dist/ade-server"
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        if token:
            key = Path(tmp) / "key"
            key.write_text(token.removeprefix("Bearer "))
            key.chmod(0o600)
            config["token_file"] = str(key)
        path = Path(tmp) / "host.json"
        path.write_text(json.dumps(config))
        proc = await asyncio.create_subprocess_exec(
            os.getenv("ADE_TEST_SERVER", str(binary)),
            "serve",
            "--config",
            str(path),
            *(["--remote"] if remote else []),
            stdin=asyncio.subprocess.DEVNULL,
        )
        try:
            socket = root / "host.sock"
            async with asyncio.timeout(10):
                while True:
                    if proc.returncode is not None:
                        raise RuntimeError("isolated execution server failed to start")
                    try:
                        _, writer = await asyncio.open_unix_connection(socket)
                    except (FileNotFoundError, ConnectionRefusedError):
                        await asyncio.sleep(0.02)
                    else:
                        writer.close()
                        await writer.wait_closed()
                        break
            yield socket
        finally:
            if proc.returncode is None:
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 8)
            except TimeoutError:
                proc.kill()
                await proc.wait()
                raise


def ade_registry(root, socket):
    return Machines(
        {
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
async def paired_ade(studio_id="studio", build_id="build"):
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
                    "ade_hosts": {
                        studio_id: {"socket": str(studio), "label": "Studio"},
                        build_id: {"socket": str(build), "label": "Build"},
                    },
                },
                root / "machines.json",
            )
            async with workspace(registry) as url:
                yield root, url


async def admin(cfg, state, action):
    endpoint = Endpoint.from_config(
        {
            "socket": str(state / "host.sock"),
            "token_file": cfg.get("token_file"),
        }
    )
    async with asyncio.timeout(12):
        return await endpoint.request("pair/admin", action)
