"""Task launches against an isolated ACP host without a terminal runtime."""

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import server
from tasks import Tasks
from tests.ade_fixture import ade_registry, echo_profiles, host_at
from tests.git_fixture import git, repository
from tests.test_tasks import task
from tests.web_client import signed_in_client


class TaskAgentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.enterContext(
            patch.dict(
                os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull
            )
        )
        profiles = {**echo_profiles(), "Missing": [str(self.root / "absent")]}
        socket = await self.enterAsyncContext(
            host_at(self.root, self.root / "unused", profiles)
        )
        self.registry = ade_registry(self.root, socket)
        self.host = self.registry.ade["studio"]
        self.remote = AsyncMock(wraps=self.host)
        self.registry.ade["studio"] = self.remote
        self.client, self.headers = await signed_in_client(self, self.registry)
        self.path = self.root / "tasks.json"
        self.launch = {
            "host": "studio",
            "program": "acp",
            "profile": "Echo",
            "cwd": str(self.root),
        }

    async def save(self, data, status=200):
        response = await self.client.post("/api/tasks", headers=self.headers, json=data)
        self.assertEqual(response.status, status)
        if status == 200:
            return await response.json()
        return await response.text()

    async def checkout(self):
        source = self.root / "repo $ data"
        await asyncio.to_thread(repository, source)
        return {
            **self.launch,
            "cwd": str(source),
            "branch": "work/topic",
            "base": git(source, "rev-parse", "HEAD"),
        }

    async def conversation(self, target):
        aid = target["block_id"]
        query = {"id": aid}
        async with asyncio.timeout(5):
            while True:
                listing = await self.host.request("agents", **query)
                row = next(a for a in listing["agents"] if a["id"] == aid)
                if row["state"] != "starting":
                    return row | listing["detail"]
                query["since"] = listing["revision"]

    async def test_add_checkout_and_link_native_conversation_without_prompt(self):
        data = task(launch=self.launch)
        first = await self.save(data)
        options = await self.checkout()
        saved = await self.save(
            dict(
                data, targets=first["targets"], version=first["version"], launch=options
            )
        )
        self.assertEqual(saved["launches"][:1], first["launches"])
        self.assertEqual(saved["targets"][:1], first["targets"])
        launch = saved["launches"][1]
        self.assertEqual(launch["state"], "ready")
        self.assertEqual(launch["label"], "ade-" + data["id"][:8] + "-2")
        self.assertEqual(launch["key"], data["id"] + "-3")
        self.assertEqual(launch["source"], options["cwd"])
        self.assertEqual(launch["base"], options["base"])
        self.assertEqual(git(launch["cwd"], "rev-parse", "HEAD"), options["base"])
        self.assertEqual(git(launch["cwd"], "branch", "--show-current"), "work/topic")
        target = launch["target"]
        self.assertEqual(saved["targets"][1], target)
        self.assertEqual(target["session_id"], "agent:" + target["block_id"])
        self.assertEqual(target["label"], "Echo 2")
        self.remote.request.assert_awaited_with(
            "agents",
            {
                "action": "create",
                "profile": "Echo",
                "cwd": launch["cwd"],
                "key": launch["key"],
            },
        )
        row = await self.conversation(target)
        self.assertEqual(row["cwd"], launch["cwd"])
        self.assertEqual((row["state"], row["turn"], row["messages"]), ("idle", 0, []))

    async def test_validate_profile_and_fields_before_checkout(self):
        options = await self.checkout()
        for change in (
            {"profile": None},
            {"profile": ""},
            {"program": "shell"},
            {"cwd": ""},
            {"command": "echo"},
            {"name": "Override"},
            {"key": "reuse"},
        ):
            await self.save(task(launch={**options, **change}), 400)
        self.remote.request.assert_not_awaited()
        error = await self.save(task(launch=dict(options, profile="Other")), 400)
        self.assertEqual(error, "未找到所选配置")
        self.remote.request.assert_awaited_once_with("agents")
        self.assertFalse(self.path.exists())

    async def test_rejection_is_distinct_from_async_startup_failure(self):
        refused = await self.save(
            task(launch=dict(self.launch, cwd=str(self.root / "gone")))
        )
        record = refused["launches"][0]
        self.assertEqual((record["state"], record["error"]), ("stopped", "invalid_cwd"))
        self.assertFalse(refused["targets"])
        saved = await self.save(task(launch=dict(self.launch, profile="Missing")))
        self.assertEqual(saved["launches"][0]["state"], "ready")
        row = await self.conversation(saved["targets"][0])
        self.assertEqual((row["state"], row["error"]), ("failed", "launch_failed"))

    async def test_lost_acknowledgement_never_reissues_create(self):
        data = task(launch=self.launch)
        accepted, resume = asyncio.Event(), asyncio.Event()

        async def lost(path, body=None):
            result = await self.host.request(path, body)
            if body:
                accepted.set()
                await resume.wait()
                raise TimeoutError()
            return result

        self.remote.request.side_effect = lost
        pending = asyncio.create_task(self.save(data))
        try:
            await asyncio.wait_for(accepted.wait(), 3)
            record = Tasks(self.path).snapshot["tasks"][data["id"]]["launches"][0]
            self.assertEqual(record["state"], "unknown")
            self.assertEqual(record["key"], data["id"] + "-1")
            await self.save(data, 409)
        finally:
            resume.set()
        saved = await pending
        self.assertEqual(saved["launches"][0], record)
        self.assertFalse(saved["targets"])
        await self.save(data, 409)
        self.assertEqual(len((await self.host.request("agents"))["agents"]), 1)
        writes = [
            call for call in self.remote.request.await_args_list if len(call.args) > 1
        ]
        self.assertEqual(len(writes), 1)

    async def test_endpoint_changed_between_profile_check_and_reservation(self):
        async def changed(path):
            self.registry.ade["studio"] = self.host
            return await self.host.request(path)

        self.remote.request.side_effect = changed
        await self.save(task(launch=await self.checkout()), 409)
        self.remote.request.assert_awaited_once_with("agents")
        self.assertFalse(self.path.exists())
        self.assertEqual((await self.host.request("agents"))["agents"], [])

    async def test_late_creation_cannot_link_to_replaced_host(self):
        async def changed(path, body=None):
            reply = await self.host.request(path, body)
            if body:
                self.registry.ade["studio"] = self.host
            return reply

        self.remote.request.side_effect = changed
        saved = await self.save(task(launch=self.launch))
        self.assertFalse(saved["targets"])
        self.assertEqual(saved["launches"][0]["state"], "unknown")
        self.assertEqual(len((await self.host.request("agents"))["agents"]), 1)

    async def test_other_task_claimed_new_agent_before_acknowledgement(self):
        other = task()

        async def claim(path, body=None):
            reply = await self.host.request(path, body)
            if path == "agents" and body:
                other["targets"].append(
                    {
                        "host": "studio",
                        "session_id": "agent:" + reply["id"],
                        "block_id": reply["id"],
                        "label": reply["name"],
                    }
                )
                await self.save(other)
            return reply

        self.remote.request.side_effect = claim
        options = await self.checkout()
        saved = await self.save(task(launch=options))
        launch = saved["launches"][0]
        self.assertEqual(launch["state"], "conflict")
        self.assertEqual(launch["base"], options["base"])
        self.assertEqual(launch["target"], other["targets"][0])
        self.assertEqual(saved["targets"], [])
        records = Tasks(self.path).snapshot["tasks"]
        self.assertEqual(records[other["id"]]["targets"], other["targets"])

    async def test_unconfirmed_checkout_never_starts_agent(self):
        async def lost(path, body=None):
            reply = await self.host.request(path, body)
            if path == "worktree" and body["create"]:
                raise TimeoutError()
            return reply

        self.remote.request.side_effect = lost
        saved = await self.save(task(launch=await self.checkout()))
        launch = saved["launches"][0]
        self.assertEqual(launch["state"], "worktree")
        self.assertTrue(Path(launch["cwd"]).is_dir())
        self.assertEqual((await self.host.request("agents"))["agents"], [])

    async def test_revocation_after_checkout_preserves_directory_and_stops_start(self):
        async def revoked(path, body=None):
            reply = await self.host.request(path, body)
            if path == "worktree" and body["create"]:
                server.sessions.clear()
            return reply

        self.remote.request.side_effect = revoked
        data = task(launch=await self.checkout())
        await self.save(data, 401)
        launch = Tasks(self.path).snapshot["tasks"][data["id"]]["launches"][0]
        self.assertEqual(launch["state"], "stopped")
        self.assertTrue(Path(launch["cwd"]).is_dir())
        self.assertEqual((await self.host.request("agents"))["agents"], [])
