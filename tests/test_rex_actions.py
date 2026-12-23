import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, call, patch

import server
from machines import Machines
from rexapi import TERM
from tests.web_client import signed_in_client

TARGET = {
    "session_id": "session:11111111-1111-1111-1111-111111111111",
    "block_id": "block:22222222-2222-2222-2222-222222222222",
}
SCRATCH = {"name": "scratch", "title": "Scratch", "source": "init.lua:2"}


class RexActions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        remote = "https://dev.example.test"
        state = root / "machines.json"
        state.write_text(
            json.dumps({"remote": {"label": "Dev", "url": remote, "enabled": True}})
        )
        self.registry = Machines(
            {
                "local_socket": str(root / "offline.sock"),
                "https_targets": [remote],
                "ade_hosts": {"studio": {"socket": str(root / "offline-ade.sock")}},
                "rex_actions": {
                    "local": ["scratch", "builtin", "args"],
                    remote: ["scratch"],
                },
            },
            state,
        )
        self.client, self.headers = await signed_in_client(self, self.registry)
        self.connect = self.enterContext(patch("rex_actions.Rex"))
        self.rex = self.connect.return_value.__aenter__.return_value
        self.rex.call = self.rpc = AsyncMock(side_effect=self.reply)
        self.block = {"creator_name": TERM, "block_id": TARGET["block_id"]}
        self.view = {
            "session_id": TARGET["session_id"],
            "windows": [{"layers": [{"blocks": [self.block]}]}],
        }
        self.action = {**SCRATCH, "kind": "lua", "source": "/private/init.lua:2"}
        self.keymap = {
            "config": {
                "instance_id": "instance",
                "generation": 1,
                "hash": "hash",
                "path": "/private/init.lua",
            },
            "actions": [
                self.action,
                {**self.action, "name": "builtin", "kind": "builtin"},
                {**self.action, "name": "args", "args": {}},
                {**self.action, "name": "unlisted"},
            ],
            "diagnostics": [],
        }
        self.result = {"client_actions": [], "result": "private"}
        self.dispatched = []

    async def reply(self, method, **payload):
        if method == "session.attach":
            return {"view": self.view}
        if method == "client.keymap":
            return self.keymap
        self.dispatched.append((method, payload))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def post(self, status=200, *, host="local", headers=None, **extra):
        response = await self.client.post(
            f"/api/{host}/rex-actions",
            json={**TARGET, "op": "list", **extra},
            headers=headers or self.headers,
        )
        self.assertEqual(response.status, status)
        self.assertNotIn("private", await response.text())
        if status == 200:
            return await response.json()

    async def intent(self):
        listed = await self.post()
        self.assertEqual(listed["actions"], [SCRATCH])
        return {"op": "run", "name": "scratch", "ticket": listed["ticket"]}

    async def test_exact_target_and_action_with_no_client_arguments(self):
        intent = await self.intent()
        self.assertEqual(await self.post(**intent), {"outcome": "completed"})
        reads = [
            call("session.attach", session_id=TARGET["session_id"]),
            call("client.keymap", server_actions="configured"),
        ]
        self.assertEqual(
            self.rpc.await_args_list,
            reads * 2
            + [call("client.action", **TARGET, action="scratch", origin="palette")],
        )
        await self.post(409, **intent)
        self.assertEqual(self.connect.call_count, 2)

    async def test_input_authorization_and_scope_before_connect(self):
        for bad in (
            {"session_id": None},
            {"block_id": ""},
            {"args": {}},
            {"op": "run"},
            {"op": "run", "ticket": "t", "name": "a" * 2048},
        ):
            await self.post(400, **bad)
        await self.post(403, host="missing")
        await self.post(403, host="studio")
        await self.post(
            403, headers={**self.headers, "Origin": "https://elsewhere.test"}
        )
        self.connect.assert_not_called()
        server.sessions["other"] = server.sessions["ok"]
        for change in (
            {"host": "remote"},
            {"session_id": TARGET["session_id"][:-1] + "0"},
            {"block_id": TARGET["block_id"][:-1] + "0"},
            {"headers": {**self.headers, "Cookie": server.cookie + "=other"}},
        ):
            intent = await self.intent()
            calls = self.connect.call_count
            await self.post(409, **intent, **change)
            await self.post(409, **intent)
            self.assertEqual(self.connect.call_count, calls)
        for name in ("args", "unlisted", "builtin"):
            await self.post(403, **{**await self.intent(), "name": name})
        self.assertFalse(self.dispatched)

    async def test_config_and_definition_changes_and_stale_reload(self):
        for obj, field, value in (
            (self.keymap["config"], "generation", 2),
            (self.keymap["config"], "instance_id", "restarted"),
            (self.keymap["config"], "hash", "edited"),
            (self.keymap["config"], "exists", False),
            (self.action, "title", "Edited"),
            (self.action, "category", "Edited"),
            (self.action, "args", None),
            (self.keymap, "diagnostics", ["private"]),
            (self.keymap, "actions", [self.action, self.action]),
        ):
            intent = await self.intent()
            with patch.dict(obj, {field: value}):
                await self.post(409, **intent)
        self.keymap["diagnostics"] = ["private"]
        await self.post(409)
        del self.keymap["actions"]
        self.keymap["diagnostics"] = []
        self.assertEqual((await self.post())["actions"], [])
        self.assertFalse(self.dispatched)

    async def test_missing_terminal_and_failed_preflight(self):
        intent = await self.intent()
        self.block["creator_name"] = "other"
        await self.post(404, **intent)
        self.block["creator_name"] = TERM
        intent = await self.intent()
        self.view["session_id"] = "other"
        await self.post(404)
        self.rpc.side_effect = RuntimeError("session_not_found")
        await self.post(404)
        self.rpc.side_effect = OSError("private")
        await self.post(502, **intent)
        await self.post(409, **intent)
        self.assertFalse(self.dispatched)

    async def test_limit_and_expiration(self):
        with (
            patch("rex_actions.LIMIT", 1),
            patch("rex_actions.monotonic", return_value=1) as now,
        ):
            first, second = await self.intent(), await self.intent()
            await self.post(409, **first)
            now.return_value += 61
            await self.post(409, **second)
        self.assertEqual(self.connect.call_count, 2)

    async def test_duplicate_in_flight_and_revocation_before_dispatch(self):
        async def race(expected, invalidate):
            intent = await self.intent()
            entered, release = asyncio.Event(), asyncio.Event()

            async def delay(method, **payload):
                if method == "client.keymap":
                    entered.set()
                    await release.wait()
                return await self.reply(method, **payload)

            with patch.object(self.rex, "call", AsyncMock(side_effect=delay)):
                async with asyncio.timeout(3):
                    request = asyncio.create_task(self.post(expected, **intent))
                    await entered.wait()
                    await self.post(409, **intent)
                    invalidate()
                    release.set()
                    await request

        with patch("rex_actions.monotonic", return_value=1) as now:
            await race(409, lambda: setattr(now, "return_value", 62))
        await race(409, lambda: setattr(self.registry, "revision", "changed"))
        with patch.dict(self.registry.actions):
            await race(403, self.registry.actions.clear)
        await race(401, server.sessions.clear)
        self.assertFalse(self.dispatched)

    async def test_never_execute_client_requests_or_retry_uncertain_actions(self):
        for index, result in enumerate(
            (
                {"client_actions": [{"command": "private"}]},
                RuntimeError("private"),
                TimeoutError(),
                ConnectionError(),
                {"client_actions": None},
                {},
            )
        ):
            intent = await self.intent()
            self.result = result
            outcome = "unknown" if index else "client_actions"
            self.assertEqual(await self.post(**intent), {"outcome": outcome})
            await self.post(409, **intent)
            self.assertEqual(len(self.dispatched), index + 1)
