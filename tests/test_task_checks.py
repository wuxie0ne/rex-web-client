import asyncio
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock

from tests.host_client import HostError
from tests.task_fixture import target, task, task_socket
from tests.web_client import signed_in_client


class CheckTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.host = AsyncMock()
        socket = await task_socket(self, self.root, self.host)
        self.config = {"ade_hosts": {"build": {"socket": str(socket)}}}
        self.client, self.headers = await signed_in_client(self, self.root, self.config)
        self.source = target()
        data = task(targets=[self.source])
        self.task = await (
            await self.client.post("/api/tasks", headers=self.headers, json=data)
        ).json()
        self.path = "/api/tasks/" + data["id"] + "/checks"
        self.data = {
            "action": "run",
            "version": 1,
            "id": str(uuid.uuid4()),
            "name": "Unit tests",
            "cwd": "/work",
            "command": "echo private-fixture",
            "remember": False,
            "source": self.source,
        }

    async def send(self, **fields):
        return await self.client.post(
            self.path, headers=self.headers, json={**self.data, **fields}
        )

    async def close(self):
        return await self.client.post(
            self.path,
            headers=self.headers,
            json={"action": "close", "id": self.data["id"]},
        )

    async def test_validation_before_launch(self):
        for data in [
            {"version": False},
            {"source": target()},
            {"cwd": "~"},
            {"command": ""},
            {"command": "bad\0"},
            {"command": "x" * 8001},
            {"name": ""},
            {"remember": 1},
            {"target": target()},
            {"id": "invalid"},
        ]:
            self.assertEqual((await self.send(**data)).status, 400)
        self.assertEqual((await self.send(version=2)).status, 409)
        self.host.request.assert_not_awaited()

    async def test_missing_directory_refusal_precedes_launch_reservation(self):
        self.host.request.side_effect = HostError(409, "missing_directory")
        result = await (await self.send()).json()
        self.assertEqual(result["state"], "skipped")
        self.assertNotIn("target", result)
        self.host.request.assert_awaited_once()

    async def test_lost_reply_and_restarts_never_retry(self):
        started, resume = asyncio.Event(), asyncio.Event()

        async def timeout(*args, **kwargs):
            started.set()
            await resume.wait()
            raise TimeoutError()

        self.host.request.side_effect = timeout
        pending = asyncio.create_task(self.send())
        await asyncio.wait_for(started.wait(), 2)
        # Restart from the durable reservation while the original host call is in flight.
        copy = self.root / "restart"
        copy.mkdir()
        (copy / "tasks.json").write_bytes((self.root / "tasks.json").read_bytes())
        restarted, headers = await signed_in_client(self, copy, self.config)
        async with restarted.get("/api/tasks", headers=headers) as response:
            run = (await response.json())["checks"][self.data["id"]]
        async with restarted.post(
            self.path, headers=headers, json=self.data
        ) as response:
            self.assertEqual(response.status, 409)
        self.assertEqual(run["state"], "unknown")
        self.assertEqual((await self.send()).status, 409)
        self.assertEqual((await self.send(id=str(uuid.uuid4()))).status, 409)
        resume.set()
        result = await (await pending).json()
        self.assertEqual(result["state"], "unknown")
        self.assertNotIn("private-fixture", (self.root / "tasks.json").read_text())
        self.assertEqual((await self.send()).status, 409)
        self.host.request.assert_awaited_once()

    async def running(self):
        ref = target()
        self.row = {
            "id": ref["block_id"],
            "label": "check-" + self.data["id"][:8],
            "exit_code": None,
        }
        self.host.request.side_effect = [self.row, {"terminals": [self.row]}]
        result = await (await self.send(remember=True)).json()
        self.assertEqual(result["state"], "running")
        self.assertEqual(result["command"], self.data["command"])
        return result

    async def observe(self, rows):
        self.host.request.side_effect = [{"terminals": rows}]
        async with self.client.get("/api/build/overview", headers=self.headers) as res:
            self.assertEqual(res.status, 200)
        async with self.client.get("/api/tasks", headers=self.headers) as res:
            return await res.json()

    async def test_reconcile_preserves_concurrent_task_edit(self):
        run = await self.running()
        edit = dict(self.task, title="Edited")
        del edit["updated"]
        self.assertEqual(
            (
                await self.client.post("/api/tasks", headers=self.headers, json=edit)
            ).status,
            200,
        )
        await self.observe([dict(self.row, exit_code=17)])
        snapshot = await self.observe([dict(self.row, exit_code=0)])
        result = snapshot["checks"][run["id"]]
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["exit_code"], 17)
        self.assertEqual(snapshot["tasks"][run["task_id"]]["title"], "Edited")

    async def test_lost_block_is_unknown_after_complete_snapshot(self):
        run = await self.running()
        result = (await self.observe([]))["checks"][run["id"]]
        self.assertEqual(result["state"], "unknown")
        self.assertNotIn("exit_code", result)

    async def test_stop_exact_block_and_guard_renames(self):
        run = await self.running()
        self.host.request.side_effect = [
            {"terminals": [dict(self.row, label="changed")]}
        ]
        self.assertEqual((await self.close()).status, 409)
        self.host.request.side_effect = [{"terminals": [self.row]}, {}]
        result = await (await self.close()).json()
        self.assertEqual(result["state"], "stopped")
        self.assertTrue(result["closed"])
        self.host.request.assert_awaited_with(
            "terminals",
            {
                "action": "destroy",
                "id": run["target"]["block_id"],
                "expected": run["label"],
                "confirm": run["label"],
            },
        )
        snapshot = await self.observe([dict(self.row, exit_code=0)])
        self.assertEqual(snapshot["checks"][run["id"]], result)
        self.assertEqual((await self.close()).status, 409)
