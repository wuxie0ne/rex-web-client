import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from tests.task_fixture import target, task, task_socket
from tests.web_client import signed_in_client


class TaskTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "tasks.json"
        self.remote = AsyncMock()
        socket = await task_socket(self, root, self.remote)
        self.client, self.headers = await signed_in_client(
            self, root, {"ade_hosts": {"build": {"socket": str(socket)}}}
        )

    async def save(self, data):
        return await self.client.post("/api/tasks", headers=self.headers, json=data)

    async def test_per_task_conflicts_events_and_persistence(self):
        ws = await self.client.ws_connect(
            "/api/sync/tasks/events", headers=self.headers
        )
        self.assertEqual(await ws.receive_json(), 0)
        entry = task(targets=[target(), target()])
        responses = await asyncio.gather(self.save(entry), self.save(entry))
        self.assertEqual(sorted(r.status for r in responses), [200, 409])
        self.assertEqual(await ws.receive_json(), 1)
        await ws.close()
        other = task()
        self.assertEqual((await self.save(other)).status, 200)
        change = dict(entry, version=1, stage="review")
        self.assertEqual((await self.save(change)).status, 200)
        self.assertEqual((await self.save(change)).status, 409)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["revision"], 3)
        self.assertEqual(saved["tasks"][entry["id"]]["stage"], "review")
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.assertEqual(
            await (await self.client.get("/api/tasks", headers=self.headers)).json(),
            saved,
        )

    async def test_archiving_releases_only_exact_block(self):
        ref = target()
        original = task(targets=[ref])
        other = task(targets=[ref])
        self.assertEqual((await self.save(original)).status, 200)
        self.assertEqual((await self.save(other)).status, 409)
        sibling = target()
        self.assertEqual((await self.save(task(targets=[sibling]))).status, 200)
        self.assertEqual(
            (await self.save(dict(original, version=1, archived=True))).status, 200
        )
        self.assertEqual((await self.save(other)).status, 200)
        self.assertEqual((await self.save(dict(original, version=2))).status, 409)

    async def test_validate_before_launch(self):
        ref = target()
        launch = {"host": "build", "cwd": "/", "program": "codex"}
        for data in [
            task(grant=True),
            task(version=False),
            task(title="  "),
            task(goal="x" * 8001),
            task(targets=[ref, ref]),
            task(targets=[dict(ref, writable=True)]),
            task(targets=[dict(ref, block_id="block:")]),
            task(stage="blocked"),
            task(launch=dict(launch, program="echo test")),
            task(launch=dict(launch, program="acp", profile="")),
            task(launch=dict(launch, cwd="")),
            task(launch=dict(launch, branch="--force")),
            task(launch=dict(launch, command=["pi"])),
            task(launch=dict(launch, host="missing")),
            task(launch=dict(launch, program="custom", command="-argument")),
            task(launch=dict(launch, program="custom", command="'unterminated")),
            task(launch=dict(launch, program="custom", command="")),
            task(launch=dict(launch, program="custom", command="echo\nrun")),
        ]:
            self.assertEqual((await self.save(data)).status, 400)
        self.assertFalse(self.path.exists())

    async def test_add_terminal_reserves_new_version_and_keeps_existing_views(self):
        data = task(targets=[target()])
        self.assertEqual((await self.save(data)).status, 200)
        launch = {
            "host": "build",
            "program": "custom",
            "command": "test-tool --flag 'one two'",
            "cwd": "/dir with ' & $(data)",
        }
        addition = dict(data, version=1, launch=launch)
        attached = target()
        self.remote.request.return_value = {
            "id": attached["block_id"],
            "label": attached["label"],
            "cwd": launch["cwd"],
        }
        self.assertEqual((await self.save(dict(addition, targets=[]))).status, 409)
        result = await (await self.save(addition)).json()
        self.assertEqual(result["targets"], data["targets"] + [attached])
        self.assertEqual(result["version"], 3)
        self.assertNotIn("--flag", self.path.read_text())
        self.assertEqual((await self.save(addition)).status, 409)
        self.remote.request.assert_awaited_once()
        path, options = self.remote.request.await_args.args
        self.assertEqual(path, "terminals")
        self.assertEqual(options["argv"], ["test-tool", "--flag", "one two"])
        self.assertEqual(options["cwd"], launch["cwd"])
