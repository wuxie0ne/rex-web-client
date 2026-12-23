"""Run the extracted execution host without the gateway checkout or user services."""

import asyncio
import json
import os
import secrets
import sys
import tarfile
import tempfile
import tomllib
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

from ade.endpoint import Endpoint
from scripts.package_host import package


class HostBundle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.bundle = self.root / "bundle.tar.gz"
        self.checkout = self.root / "ade-host"
        self.state = self.root / "state"
        # No inherited Python path, systemctl, Tailscale, core or login session.
        self.env = {"HOME": str(self.root), "PATH": str(self.root / "empty")}
        package(self.bundle)

    def test_repeatable_and_host_only(self):
        other = self.root / "second.tar.gz"
        package(other)
        self.assertEqual(self.bundle.read_bytes(), other.read_bytes())
        with tarfile.open(self.bundle) as archive:
            for member in archive:
                self.assertTrue(member.isfile() and member.name.startswith("ade-host/"))
                self.assertFalse(member.uname or member.gname)
                self.assertTrue(
                    member.name.endswith(
                        (".py", "/LICENSE", "/requirements-host.txt", "/mise.toml")
                    )
                )
            config = tomllib.loads(
                archive.extractfile("ade-host/mise.toml").read().decode()
            )
        self.assertEqual(set(config["tools"]), {"python", "uv"})
        self.assertEqual(set(config["tasks"]), {"ade-host", "ade-remote", "ade-setup"})

    @asynccontextmanager
    async def host(self):
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "ade.host",
            "--remote",
            cwd=self.checkout,
            env=self.env,
            stdout=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(8):
                while not (self.state / "remote.sock").is_socket():
                    self.assertIsNone(proc.returncode)
                    await asyncio.sleep(0.02)
            yield
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 8)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
                    raise

    async def cli(self, *options):
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "ade.remote",
            *options,
            cwd=self.checkout,
            env=self.env,
            stdout=asyncio.subprocess.PIPE,
        )
        output, _ = await proc.communicate()
        self.assertEqual(proc.returncode, 0)
        return output.decode().splitlines()[-1]

    @unittest.skipIf(os.getuid() == 0, "The remote CLI requires a regular account")
    async def test_pairing_survives_a_host_restart(self):
        with tarfile.open(self.bundle) as archive:
            archive.extractall(self.root, filter="data")
        (self.checkout / "ade-host.json").write_text(
            json.dumps(
                {
                    "state_dir": str(self.state),
                    "hc_socket": str(self.root / "unused.sock"),
                }
            )
        )
        url = "https://build.example.com"
        endpoint = Endpoint.from_config({"socket": self.state / "remote.sock"})
        token = secrets.token_urlsafe(32)
        async with self.host():
            address, code = (await self.cli("--url", url)).split()
            self.assertEqual(address, url)
            result = await endpoint.request(
                "pair", {"code": code, "origin": url, "token": token}
            )
            self.assertEqual(result, {"paired": True})
        async with self.host(), endpoint.connection() as client:
            headers = {"Authorization": "Bearer " + token}
            async with client.get("/v1/agents", headers=headers) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual((await response.json())["profiles"], [])
            await self.cli("--revoke")
            async with client.get("/v1/agents", headers=headers) as response:
                self.assertEqual(response.status, 401)
