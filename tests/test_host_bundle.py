"""Run the standalone distribution with a private home, core and no Tailscale."""

import asyncio
import json
import platform
import shutil
import tempfile
import unittest
from pathlib import Path
from contextlib import suppress

from aiohttp import ClientConnectionError
from ade.endpoint import Endpoint
from ade.hc import HcClient


class HostBundle(unittest.IsolatedAsyncioTestCase):
    async def test_distribution(self):
        arch = {"aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
        source = Path("dist") / f"ade-server-linux-{arch}"
        if not source.exists():
            self.skipTest(
                "run mise run ade-bundle for the executable distribution test"
            )
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        binary = shutil.copyfile(source, root / "ade-server")
        binary.chmod(0o700)
        state = root / "state"
        config = root / "host.json"
        config.write_text(json.dumps({"state_dir": str(state)}))
        env = {
            "HOME": str(root),
            "XDG_RUNTIME_DIR": str(root),
            "XDG_STATE_HOME": str(root),
            "XDG_CONFIG_HOME": str(root),
            "SHELL": "/bin/sh",
            "PATH": str(root),
        }

        async def run(*cmd):
            return await asyncio.create_subprocess_exec(
                binary,
                cmd[0],
                "--config",
                config,
                *cmd[1:],
                env=env,
                cwd=root,
                stdout=asyncio.subprocess.PIPE,
            )

        async def command(*cmd):
            proc = await run(*cmd)
            out, _ = await asyncio.wait_for(proc.communicate(), 10)
            self.assertEqual(proc.returncode, 0)
            return out.decode()

        local = Endpoint.from_config({"socket": str(state / "host.sock")})
        try:
            for attempt in range(2):
                proc = await run("serve", "--remote")
                try:
                    async with asyncio.timeout(10):
                        while True:
                            self.assertIsNone(proc.returncode)
                            try:
                                info = await local.request("info")
                            except (OSError, ConnectionError, ClientConnectionError):
                                await asyncio.sleep(0.05)
                            else:
                                break
                    self.assertIn(
                        "Remote authentication OK", await command("doctor", "--remote")
                    )
                    if not attempt:
                        first = info
                        result = await command(
                            "pair", "--url", "https://build.example.com"
                        )
                        url, code = result.splitlines()[-1].split()
                        token = "Z" * 43
                        remote = Endpoint.from_config(
                            {"socket": str(state / "remote.sock")}
                        )
                        self.assertEqual(
                            await remote.request(
                                "pair", {"origin": url, "code": code, "token": token}
                            ),
                            {"paired": True},
                        )
                    else:
                        self.assertEqual(info["host_id"], first["host_id"])
                        self.assertNotEqual(info["instance_id"], first["instance_id"])
                        ident = (await command("devices")).strip()
                        self.assertEqual(len(ident), 16)
                        await command("revoke", ident)
                        self.assertEqual(await command("devices"), "")
                finally:
                    if proc.returncode is None:
                        proc.terminate()
                    await asyncio.wait_for(proc.wait(), 8)
        finally:
            if (state / "hc.sock").is_socket():
                with suppress(OSError, ConnectionError, ClientConnectionError):
                    async with HcClient(state / "hc.sock") as hc:
                        await hc.call("server.stop")
