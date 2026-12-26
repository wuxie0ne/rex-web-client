import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from tests.ade_fixture import studio_config
from tests.web_client import signed_in_client


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "workspaces.json"
        self.client, self.headers = await signed_in_client(
            self, root, studio_config(root / "unused.sock")
        )
        self.groups = [
            {"id": "unassigned", "members": [], "tabs": [{"id": "one", "layout": {}}]}
        ]

    async def save(self, revision, groups, *, ranges=False):
        return await self.client.post(
            "/api/workspaces",
            headers=self.headers
            | ({"X-ADE-Layout": "commit-ranges"} if ranges else {}),
            json={"revision": revision, "workspaces": groups},
        )

    async def test_bootstrap_requires_login_and_matches_independent_reads(self):
        path = "/api/bootstrap"
        denied = await self.client.get(path, headers={"Host": self.headers["Host"]})
        self.assertEqual(denied.status, 401)
        self.assertEqual((await self.save(0, self.groups)).status, 200)
        response = await self.client.get(path, headers=self.headers)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        data = await response.json()
        for key, route in (("layout", "workspaces"), ("fleet", "machines")):
            separate = await self.client.get("/api/" + route, headers=self.headers)
            self.assertEqual(data[key], await separate.json())

    async def test_logout_during_layout_upload(self):
        async def body():
            yield b'{"revision":0,'
            async with self.client.post(
                "/api/logout", headers=self.headers
            ) as response:
                response.raise_for_status()
            yield b'"workspaces":' + json.dumps(self.groups).encode() + b"}"

        async with self.client.post(
            "/api/workspaces", headers=self.headers, data=body()
        ) as response:
            self.assertEqual(response.status, 401)
        self.assertFalse(self.path.exists())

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
            json.loads(self.path.read_text()),
            {"revision": 1, "workspaces": self.groups},
        )
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.assertEqual((await self.save(0, [])).status, 409)

    async def test_fixed_ranges_protect_reads_writes_and_conflict_snapshots(self):
        path = "/api/workspaces"
        updated = self.headers | {"X-ADE-Layout": "commit-ranges"}
        view = {"kind": "changes", "path": "/work", "base": "a" * 40, "head": "b" * 40}
        target = {
            "host": "studio",
            "session_id": "view:id",
            "block_id": "id",
            "view": view,
        }
        split = {
            "direction": "horizontal",
            "ratio": 1,
            "children": [{}, {"target": target}],
        }
        pinned = [
            dict(
                self.groups[0],
                tabs=[*self.groups[0]["tabs"], {"id": "two", "layout": split}],
            )
        ]
        self.assertEqual((await self.save(0, pinned)).status, 412)
        self.assertEqual((await self.save(0, pinned, ranges=True)).status, 200)
        # A legacy tab may know even the latest revision from a WS notification.
        for response in (
            await self.client.get(path, headers=self.headers),
            await self.save(0, self.groups),
            await self.save(1, self.groups),
        ):
            self.assertEqual(response.status, 412)
            self.assertNotIn(view["head"], await response.text())
        conflict = await self.save(0, self.groups, ranges=True)
        self.assertEqual(conflict.status, 409)
        snapshot = {"revision": 1, "workspaces": pinned}
        legacy = await self.client.get("/api/bootstrap", headers=self.headers)
        self.assertEqual(legacy.status, 412)
        current = await self.client.get("/api/bootstrap", headers=updated)
        self.assertEqual((await current.json())["layout"], snapshot)
        self.assertEqual(await conflict.json(), snapshot)
        self.assertEqual(
            await (await self.client.get(path, headers=updated)).json(), snapshot
        )
        self.assertEqual(json.loads(self.path.read_text()), snapshot)
        self.assertEqual((await self.save(1, self.groups, ranges=True)).status, 200)
        self.assertEqual(
            (await self.client.get(path, headers=self.headers)).status, 200
        )
        self.assertEqual((await self.save(2, self.groups)).status, 200)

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

    async def test_view_persists_only_an_explicit_host_resource(self):
        target = {
            "host": "studio",
            "block_id": "node",
            "session_id": "view:node",
            "view": {"kind": "preview", "path": "/work/README.md"},
        }
        leaf = self.groups[0]["tabs"][0]["layout"]
        leaf["target"] = target
        self.assertEqual((await self.save(0, self.groups)).status, 200)
        self.assertEqual(json.loads(self.path.read_text())["workspaces"], self.groups)
        for view in [
            {"kind": "preview", "path": "https://example.invalid"},
            {"kind": "preview", "path": "/work/../private"},
            {"kind": "files", "path": "/", "body": "private"},
            {"kind": "files", "path": "/", "base": "a" * 40},
            {"kind": "changes", "path": "/", "base": None},
            {"kind": "changes", "path": "/", "base": "HEAD"},
            {"kind": "changes", "path": "/", "base": "a" * 41},
            {"kind": "changes", "path": "/", "head": "f" * 40},
            {"kind": "changes", "path": "/", "base": "a" * 40, "head": None},
            {"kind": "changes", "path": "/", "base": "a" * 40, "head": "HEAD"},
            {"kind": "changes", "path": "/", "base": "a" * 40, "head": "f" * 64},
            {"kind": "files", "path": "/", "base": "a" * 40, "head": "f" * 40},
            {"kind": "terminal", "path": "/"},
            None,
        ]:
            leaf["target"] = dict(target, view=view)
            self.assertEqual((await self.save(1, self.groups)).status, 400)
        leaf["target"] = dict(target, session_id="other")
        self.assertEqual((await self.save(1, self.groups)).status, 400)
        leaf["target"] = {k: v for k, v in target.items() if k != "view"}
        self.assertEqual((await self.save(1, self.groups)).status, 400)
        revision = 1
        for size in (40, 64):
            base = {"kind": "changes", "path": "/work", "base": "f" * size}
            for view in (base, dict(base, head="a" * size)):
                leaf["target"] = dict(target, view=view)
                self.assertEqual(
                    (await self.save(revision, self.groups, ranges=True)).status, 200
                )
                self.assertEqual(
                    json.loads(self.path.read_text())["workspaces"], self.groups
                )
                revision += 1
