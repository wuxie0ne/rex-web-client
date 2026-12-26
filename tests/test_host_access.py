"""Revoking a paired gateway stops work still waiting at the private host."""

import asyncio
import json
import secrets
import tempfile
import unittest
import uuid
from pathlib import Path
from urllib.parse import urlencode

from ade.endpoint import Endpoint
from tests.ade_fixture import host_at
from tests.git_fixture import git, repository
from tests.hc_fixture import isolated_hc


class InFlightGrant(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        hc = await self.enterAsyncContext(isolated_hc())
        sock = await self.enterAsyncContext(host_at(self.root, hc, remote=True))
        self.admin = Endpoint.from_config({"socket": sock})
        remote = Endpoint.from_config({"socket": self.root / "remote.sock"})
        self.client = await self.enterAsyncContext(remote.connection())
        url = "https://fixture.lab.ts.net"
        code = (await self.admin.request("pair/admin", {"origin": url}))["code"]
        token = secrets.token_urlsafe(32)
        async with self.client.post(
            "/v1/pair", json={"origin": url, "code": code, "token": token}
        ) as res:
            self.assertEqual(res.status, 200)
        self.client.headers["Authorization"] = "Bearer " + token

    async def revoke_during_body(self, path, data):
        # Go sends 100 Continue only after authentication when the handler
        # starts reading the body. Hold back the last byte until revoked.
        body = json.dumps(data).encode()
        headers = (
            f"POST /v1/{path} HTTP/1.1\r\nHost: localhost\r\n"
            f"Authorization: {self.client.headers['Authorization']}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
            "Expect: 100-continue\r\nConnection: close\r\n\r\n"
        )
        async with asyncio.timeout(5):
            reader, writer = await asyncio.open_unix_connection(
                self.root / "remote.sock"
            )
            try:
                writer.write(headers.encode())
                await writer.drain()
                self.assertIn(b"100 Continue", await reader.readuntil(b"\r\n\r\n"))
                writer.write(body[:-1])
                await writer.drain()
                await self.admin.request("pair/admin", {"revoke": True})
                try:
                    self.assertEqual(await reader.read(), b"")
                except ConnectionResetError:
                    pass
            finally:
                writer.close()
                await writer.wait_closed()
            async with self.client.get("/v1/info") as res:
                self.assertEqual(res.status, 401)

    async def test_waiting_terminal_close(self):
        session = await self.admin.request(
            "terminals", {"action": "create", "label": "keep", "key": uuid.uuid4().hex}
        )
        cmd = {
            "action": "destroy",
            "id": session["id"],
            "expected": "keep",
            "confirm": "keep",
        }
        await self.revoke_during_body("terminals", cmd)
        self.assertEqual(
            (await self.admin.request("terminals"))["terminals"][0]["id"], session["id"]
        )

    async def test_waiting_agent_create(self):
        data = {
            "action": "create",
            "key": uuid.uuid4().hex,
            "profile": "Echo",
            "cwd": str(self.root),
        }
        await self.revoke_during_body("agents", data)
        self.assertFalse((await self.admin.request("agents"))["agents"])

    async def test_waiting_file_save(self):
        path = self.root / "note"
        path.write_text("original")
        body = {
            "base": (await self.admin.request("files/preview", path=str(path)))[
                "version"
            ],
            "text": "edited",
        }
        await self.revoke_during_body(
            "files/save?" + urlencode({"path": str(path)}), body
        )
        self.assertEqual(path.read_text(), "original")

    async def test_waiting_checkout(self):
        repo = self.root / "topic"
        repository(repo)
        data = {
            "cwd": str(repo),
            "base": git(repo, "rev-parse", "HEAD"),
            "branch": "feature",
            "label": "ade-12345678",
            "create": True,
        }
        await self.revoke_during_body("worktree", data)
        self.assertFalse((self.root / "topic-ade-12345678").exists())
