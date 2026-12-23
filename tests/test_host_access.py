"""Revoking a paired gateway stops work still waiting at the private host."""

import secrets
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from aiohttp import web

import file_worker
import worktrees
from ade.endpoint import Endpoint
from ade.terminals import Terminals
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

    def revoke_after(self, obj, method):
        original = getattr(obj, method)

        async def pause(*args, **kwargs):
            result = await original(*args, **kwargs)
            if obj != web.Request or args[0].path != "/v1/pair/admin":
                await self.admin.request("pair/admin", {"revoke": True})
            return result

        return patch.object(obj, method, pause)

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
        with self.revoke_after(Terminals, "rows"):
            async with self.client.post("/v1/terminals", json=cmd) as res:
                self.assertEqual(res.status, 401)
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
        with self.revoke_after(web.Request, "read"):
            async with self.client.post("/v1/agents", json=data) as res:
                self.assertEqual(res.status, 401)
        self.assertFalse((await self.admin.request("agents"))["agents"])

    async def test_waiting_file_save(self):
        path = self.root / "note"
        path.write_text("original")
        body = {
            "base": file_worker.version(path.stat(), path.read_bytes()),
            "text": "edited",
        }
        with self.revoke_after(web.Request, "read"):
            async with self.client.post(
                "/v1/files/save", params={"path": str(path)}, json=body
            ) as res:
                self.assertEqual(res.status, 401)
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
        with self.revoke_after(worktrees, "destination"):
            async with self.client.post("/v1/worktree", json=data) as res:
                self.assertEqual(res.status, 401)
        self.assertFalse((self.root / "topic-ade-12345678").exists())
