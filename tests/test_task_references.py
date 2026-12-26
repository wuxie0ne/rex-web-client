"""Task references are metadata only and never claim panes or read a host."""

import asyncio
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock

from tests.task_fixture import target, task, task_socket
from tests.web_client import signed_in_client

FILE = {"kind": "file", "host": "studio", "path": "/work/screen.png"}
DIFF = {
    "kind": "diff",
    "host": "build",
    "path": "/work",
    "file": "src/app.py",
    "base": "c" * 40,
}


def add(version=1, **fields):
    return {
        "action": "add",
        "id": str(uuid.uuid4()),
        "version": version,
        "source": FILE,
        "digest": "a" * 64,
        "format": "image",
        "partial": False,
        **fields,
    }


class TaskReferences(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "tasks.json"
        self.remote = AsyncMock()
        socket = await task_socket(self, root, self.remote)
        self.client, self.headers = await signed_in_client(
            self,
            root,
            {
                "ade_hosts": {
                    "build": {"socket": str(root / "unused")},
                    "studio": {"socket": str(socket)},
                }
            },
        )
        self.task = task()
        self.url = f"/api/tasks/{self.task['id']}/references"
        await self.post(self.task, url="/api/tasks")

    async def without_hosts(self):
        # Reopen a copy of the saved document with only an unrelated host.
        root = self.path.parent / "other"
        root.mkdir()
        (root / "tasks.json").write_bytes(self.path.read_bytes())
        self.path = root / "tasks.json"
        self.client, self.headers = await signed_in_client(
            self, root, {"ade_hosts": {"other": {"socket": str(root / "unused")}}}
        )

    async def post(self, data, status=200, url=None):
        async with self.client.post(
            url or self.url, headers=self.headers, json=data
        ) as response:
            self.assertEqual(response.status, status, await response.text())
            if status == 200:
                return await response.json()
            return await response.text()

    async def test_metadata_survives_edit_and_offline_archive_removal(self):
        key = str(uuid.uuid4())
        terminal = {
            "kind": "terminal",
            "host": "studio",
            "session_id": "term:" + key,
            "block_id": key,
        }
        other = target()
        await self.post(task(targets=[other]), url="/api/tasks")
        other.pop("label")
        requests = [
            add(),
            add(2, source=DIFF, format="diff", partial=True),
            add(3, source=terminal, format="screen"),
            add(4, source=dict(other, kind="terminal"), format="screen"),
        ]
        for body in requests:
            saved = await self.post(body)
            self.assertEqual(saved["version"], body["version"] + 1)
            self.assertEqual(saved["targets"], [])
            ref = saved["references"][-1]
            self.assertGreater(ref["created"], 0)
            expected = {k: v for k, v in body.items() if k not in ("action", "version")}
            self.assertEqual(ref, dict(expected, created=ref["created"]))
        edit = dict(self.task, version=5, goal="Revise", stage="review")
        await self.post(dict(edit, references=[]), 400, "/api/tasks")
        changed = await self.post(edit, url="/api/tasks")
        self.assertEqual(changed["references"], saved["references"])
        archived = await self.post(
            dict(edit, version=6, archived=True), url="/api/tasks"
        )
        self.assertEqual(archived["references"], saved["references"])
        await self.post(add(7, digest="b" * 64), 409)
        await self.without_hosts()
        remove = {"action": "remove", "version": 7, "id": requests[0]["id"]}
        result = await self.post(remove)
        self.assertEqual(result["references"], saved["references"][1:])
        self.assertEqual(
            json.loads(self.path.read_text())["tasks"][result["id"]], result
        )
        await self.post(dict(remove, version=8), 409)
        self.remote.request.assert_not_called()

    async def test_commit_pair_is_distinct_from_a_live_patch(self):
        await self.post(add(source=DIFF, format="diff"))
        pinned = dict(DIFF, head="d" * 40)
        self.headers["X-ADE-Layout"] = "commit-ranges"
        record = await self.post(add(2, source=pinned, format="diff"))
        self.assertEqual(record["references"][-1]["source"], pinned)
        del self.headers["X-ADE-Layout"]
        async with self.client.get("/api/tasks", headers=self.headers) as response:
            legacy = (await response.json())["tasks"][self.task["id"]]
            self.assertEqual(legacy["references"], record["references"][:1])
        edited = await self.post(
            dict(self.task, version=3, goal="Recheck"), url="/api/tasks"
        )
        self.assertEqual(edited["references"], record["references"][:1])
        self.assertEqual(
            json.loads(self.path.read_text())["tasks"][self.task["id"]]["references"],
            record["references"],
        )
        self.remote.request.assert_not_called()

    async def test_only_exact_supported_sources_are_accepted(self):
        for body in (
            add(text="private"),
            add(command="private"),
            add(source=dict(FILE, label="private")),
            add(source=dict(FILE, url="https://private.invalid")),
            add(source=dict(FILE, path="https://private.invalid")),
            add(source=dict(FILE, path="/a/../b")),
            add(source=dict(FILE, path="/proc/self/environ")),
            add(source=dict(FILE, path="/a/" + "x" * 4096)),
            add(source=dict(FILE, path=[])),
            add(source=dict(FILE, kind="url")),
            add(source=DIFF),
            add(source=dict(DIFF, file="../escape"), format="diff"),
            add(source=dict(DIFF, file="/absolute"), format="diff"),
            add(source=dict(DIFF, base="HEAD"), format="diff"),
            add(source=dict(DIFF, head="HEAD"), format="diff"),
            add(source=dict(DIFF, head="d" * 64), format="diff"),
            add(source=dict(DIFF, file=".git/config"), format="diff"),
            add(source=dict(target(), kind="terminal"), format="screen"),
            add(source=dict(FILE, host="bad/host")),
            add(digest="A" * 64),
            add(digest="f" * 63),
            add(partial=1),
            add(created=0),
            add(version=True),
            add(id="bad"),
            add(action="remove"),
        ):
            await self.post(body, 400)
        bid = str(uuid.uuid4())
        screen = {"kind": "terminal", "host": "studio", "block_id": bid}
        for sid in ("agent:" + bid, "term:" + str(uuid.uuid4()), "view:" + bid):
            await self.post(
                add(source=dict(screen, session_id=sid), format="screen"), 400
            )
        await self.post(add(source=dict(FILE, host="missing")), 409)
        self.remote.request.assert_not_called()
        self.assertNotIn("private", self.path.read_text())
        self.assertEqual(json.loads(self.path.read_text())["revision"], 1)

    async def test_unavailable_host_rejects_all_new_references(self):
        source = dict(target(), kind="terminal")
        source.pop("label")
        body = add(source=source, format="screen")
        await self.post(body)
        await self.without_hosts()
        await self.post(add(2), 409)
        await self.post(add(2, source=DIFF, format="diff"), 409)
        await self.post(add(2, digest="b" * 64, source=source, format="screen"), 409)
        saved = await self.post({"action": "remove", "id": body["id"], "version": 2})
        self.assertEqual(saved["references"], [])

    async def test_version_conflicts_duplicates_and_limit(self):
        async def write(body):
            async with self.client.post(self.url, headers=self.headers, json=body) as r:
                return r.status

        statuses = await asyncio.gather(write(add()), write(add(digest="b" * 64)))
        self.assertEqual(sorted(statuses), [200, 409])
        saved = json.loads(self.path.read_text())["tasks"][self.task["id"]]
        (ref,) = saved["references"]
        await self.post(add(2, id=ref["id"], digest="c" * 64), 409)
        await self.post(add(2, digest=ref["digest"]), 409)
        for version in range(2, 25):
            saved = await self.post(add(version, digest=f"{version:064x}"))
        self.assertEqual(len(saved["references"]), 24)
        self.assertEqual(
            "portico.reference_limit", await self.post(add(25, digest="c" * 64), 409)
        )

    async def test_launch_and_recovery_preserve_references(self):
        started, resume = asyncio.Event(), asyncio.Event()

        async def agent(route, body=None):
            self.assertEqual(route, "agents")
            if body is None:
                return {"profiles": ["Echo"]}
            if body["action"] == "create":
                started.set()
                await resume.wait()
                raise TimeoutError()
            self.assertEqual(body["action"], "lookup_start")
            return {"id": str(uuid.uuid4()), "name": "Echo"}

        self.remote.request.side_effect = agent
        saved = await self.post(add(format="text"))
        launch = {"program": "acp", "host": "studio", "cwd": "/work", "profile": "Echo"}
        body = dict(self.task, version=2, launch=launch)
        pending = asyncio.create_task(self.post(body, url="/api/tasks"))
        try:
            await asyncio.wait_for(started.wait(), 2)
            await self.post(add(3, digest="b" * 64), 409)
            ref = saved["references"][0]
            await self.post({"action": "remove", "version": 3, "id": ref["id"]}, 409)
        finally:
            resume.set()
            result = await pending
        self.assertEqual(result["references"], saved["references"])
        self.assertEqual(result["launches"][0]["state"], "unknown")
        recovered = await self.post(
            {"version": 4, "key": result["launches"][0]["key"]},
            url=f"/api/tasks/{self.task['id']}/recover",
        )
        self.assertEqual(recovered["references"], saved["references"])
        self.assertEqual(len(recovered["targets"]), 1)
