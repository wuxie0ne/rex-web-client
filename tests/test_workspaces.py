import asyncio
import tempfile
import unittest
from pathlib import Path

from machines import Machines
from tests.web_client import signed_in_client
from workspaces import Workspaces


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "workspaces.json"
        self.client, self.headers = await signed_in_client(
            self, Machines({}, root / "machines.json")
        )
        self.groups = [
            {"id": "unassigned", "members": [], "tabs": [{"id": "one", "layout": {}}]}
        ]

    async def save(self, revision, groups):
        return await self.client.post(
            "/api/workspaces",
            headers=self.headers,
            json={"revision": revision, "workspaces": groups},
        )

    async def test_concurrent_import_and_restart(self):
        ws = await self.client.ws_connect(
            "/api/sync/workspaces/events", headers=self.headers
        )
        self.assertEqual(await ws.receive_json(), 0)
        results = await asyncio.gather(
            self.save(0, self.groups), self.save(0, self.groups)
        )
        self.assertEqual(sorted(r.status for r in results), [200, 409])
        self.assertEqual(await ws.receive_json(), 1)
        await ws.close()
        self.assertEqual(
            Workspaces(self.path).snapshot, {"revision": 1, "workspaces": self.groups}
        )
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.assertEqual((await self.save(0, [])).status, 409)

    async def test_invalid_and_private_fields(self):
        tab = self.groups[0]["tabs"][0]
        target = {"host": "local", "session_id": "a", "block_id": "b"}
        leaf = {"target": target}
        for layout in [
            {"active": True},
            {"target": dict(target, writable=True)},
            {"direction": "vertical", "ratio": 1, "children": [leaf, leaf]},
            {"direction": "horizontal", "ratio": 2, "children": [{}, leaf]},
        ]:
            tab["layout"] = layout
            self.assertEqual((await self.save(0, self.groups)).status, 400)
        self.assertFalse(self.path.exists())
