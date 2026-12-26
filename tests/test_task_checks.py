import asyncio
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock

from ade.endpoint import HostError
from machines import Machines
from task_checks import CHECKS, check_argv
from tasks import Tasks
from tests.test_tasks import target, task
from tests.web_client import signed_in_client


class CheckTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        registry = Machines(
            {"ade_hosts": {"build": {"socket": str(self.root / "unused")}}},
            self.root / "machines.json",
        )
        self.host = registry.ade["build"] = AsyncMock()
        self.client, self.headers = await signed_in_client(self, registry)
        self.checks = self.client.server.app[CHECKS]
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

    async def test_validation_and_launch_arguments(self):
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
        cwd = "/path ' $(literal) with spaces"
        argv = check_argv(cwd, self.data["command"])
        self.assertEqual(argv[-2:], [cwd, self.data["command"]])
        self.assertNotIn(cwd, argv[2])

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
        run = Tasks(self.root / "tasks.json").snapshot["checks"][self.data["id"]]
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

    async def test_reconcile_only_original_block_and_host(self):
        run = await self.running()
        self.assertFalse(self.checks.tracked("other"))
        active = self.checks.tracked("build")
        self.assertEqual(active, [run])
        await self.checks.observe(active, [{**self.source, "exit_code": 0}], full=False)
        self.assertEqual(self.checks.tracked("build"), active)
        edit = dict(self.task, title="Edited")
        del edit["updated"]
        self.assertEqual(
            (
                await self.client.post("/api/tasks", headers=self.headers, json=edit)
            ).status,
            200,
        )
        await self.checks.observe(
            active, [{**run["target"], "exit_code": 17}], full=True
        )
        await self.checks.observe(
            active, [{**run["target"], "exit_code": 0}], full=True
        )
        self.assertFalse(self.checks.tracked("build"))
        snapshot = Tasks(self.root / "tasks.json").snapshot
        result = snapshot["checks"][run["id"]]
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["exit_code"], 17)
        self.assertEqual(snapshot["tasks"][run["task_id"]]["title"], "Edited")

    async def test_lost_block_is_unknown_only_after_complete_snapshot(self):
        run = await self.running()
        active = self.checks.tracked("build")
        await self.checks.observe(active, [], full=False)
        self.assertEqual(self.checks.tracked("build"), [run])
        await self.checks.observe(active, [], full=True)
        result = self.checks.store.snapshot["checks"][run["id"]]
        self.assertEqual(result["state"], "unknown")
        self.assertNotIn("exit_code", result)

    async def test_close_cannot_restore_a_forgotten_command(self):
        run = await self.running()
        await self.checks.observe(
            self.checks.tracked("build"), [{**run["target"], "exit_code": 0}], full=True
        )

        async def close(method, body=None):
            self.assertEqual(method, "terminals")
            if body is None:
                return {"terminals": [dict(self.row, exit_code=0)]}
            self.assertEqual(body["action"], "destroy")
            response = await self.client.post(
                self.path,
                headers=self.headers,
                json={"action": "forget", "id": run["id"]},
            )
            self.assertEqual(response.status, 200)
            return {}

        self.host.request.side_effect = close
        self.assertEqual((await self.close()).status, 200)
        self.assertNotIn("private-fixture", (self.root / "tasks.json").read_text())

    async def test_stop_exact_block_and_guard_renames(self):
        run = await self.running()
        active = self.checks.tracked("build")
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
        await self.checks.observe(
            active, [{**run["target"], "exit_code": 0}], full=True
        )
        self.assertEqual(self.checks.store.snapshot["checks"][run["id"]], result)
        self.assertEqual((await self.close()).status, 409)
