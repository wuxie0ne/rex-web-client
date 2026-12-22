import asyncio
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

from machines import Machines
from session_ops import change
from tasks import Tasks
from tests.web_client import signed_in_client


def task(**fields):
    return {
        "id": str(uuid.uuid4()),
        "version": 0,
        "title": "Restore connection",
        "goal": "Preserve drafts",
        "archived": False,
        "stage": "active",
        "targets": [],
        **fields,
    }


def target():
    return {
        "host": "local",
        "session_id": "session:" + str(uuid.uuid4()),
        "block_id": "block:" + str(uuid.uuid4()),
        "label": "demo",
    }


class TaskTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "tasks.json"
        self.client, self.headers = await signed_in_client(
            self,
            Machines({"local_socket": str(root / "unused")}, root / "machines.json"),
        )

    async def save(self, data):
        return await self.client.post("/api/tasks", headers=self.headers, json=data)

    async def test_per_task_conflicts_events_and_restart(self):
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
        saved = Tasks(self.path).snapshot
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
        sibling = dict(ref, block_id=target()["block_id"])
        self.assertEqual((await self.save(task(targets=[sibling]))).status, 200)
        self.assertEqual(
            (await self.save(dict(original, version=1, archived=True))).status, 200
        )
        self.assertEqual((await self.save(other)).status, 200)
        self.assertEqual((await self.save(dict(original, version=2))).status, 409)

    async def test_validate_before_launch(self):
        ref = target()
        launch = {"host": "local", "cwd": "/", "program": "codex"}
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
            task(launch=dict(launch, cwd="")),
            task(launch=dict(launch, branch="--force", base="abcd")),
            task(launch=dict(launch, command=["pi"])),
            task(launch=dict(launch, host="missing")),
        ]:
            self.assertEqual((await self.save(data)).status, 400)
        self.assertFalse(self.path.exists())

    async def test_restart_and_duplicate_request_never_relaunch(self):
        started = asyncio.Event()
        finish = asyncio.Event()

        async def slow_start(request, entry):
            started.set()
            await finish.wait()
            raise ConnectionError()

        data = task(launch={"host": "local", "program": "shell", "cwd": ""})
        with patch("tasks.start", side_effect=slow_start) as start:
            pending = asyncio.create_task(self.save(data))
            await asyncio.wait_for(started.wait(), 2)
            self.assertEqual((await self.save(data)).status, 409)
            self.assertEqual(
                Tasks(self.path).snapshot["tasks"][data["id"]]["launch"]["state"],
                "unknown",
            )
            finish.set()
            self.assertEqual(
                (await (await pending).json())["launch"]["state"], "unknown"
            )
            start.assert_awaited_once()

    async def test_directory_and_program_are_arguments(self):
        r = AsyncMock()
        r.call.return_value = {
            "session_id": "s",
            "initial_windows": [{"block_ids": ["b"]}],
        }
        cwd = "/dir with ' & $(data)"
        await change(
            r,
            {"action": "create", "key": "x" * 16, "label": "demo", "cwd": cwd},
            agent="pi",
        )
        options = r.call.await_args_list[0].kwargs["initial_windows"][0]["layout"][
            "block"
        ]["options"]
        self.assertEqual(options["command"][-2:], [cwd, "pi"])
        self.assertNotIn(cwd, options["command"][2])
