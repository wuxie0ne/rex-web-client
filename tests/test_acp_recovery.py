"""History recovery against a real stdio process with no account or network."""

import asyncio
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from aiohttp import ClientSession, ServerDisconnectedError, UnixConnector, web

from ade import agents
from browser_session import AUTHORIZED
from machines import REGISTRY
from tests.ade_fixture import ade_registry, host_at


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.cwd = str(self.root)
        fake = [
            sys.executable,
            "-I",
            str(Path(__file__).with_name("fake_acp_history.py")),
        ]
        self.profiles = {"Saved": fake, "Alias": fake}
        for mode in (
            "auth",
            "changed",
            "count",
            "empty",
            "gone",
            "hang",
            "large",
            "long",
            "malformed",
            "no-list",
            "no-load",
        ):
            self.profiles[mode] = [*fake, mode]
        await self.start_host()

    async def start_host(self):
        self.host = host_at(self.root / "state", self.root / "unused", self.profiles)
        socket = await self.host.__aenter__()
        self.addAsyncCleanup(self.stop_host)
        self.client = await self.enterAsyncContext(
            ClientSession("http://localhost", connector=UnixConnector(socket))
        )

    async def stop_host(self):
        if self.host is not None:
            await self.host.__aexit__(None, None, None)
            self.host = None

    async def post(self, action="discover", status=200, **fields):
        data = {
            "key": uuid.uuid4().hex,
            "action": action,
            "profile": "Saved",
            "cwd": self.cwd,
            **fields,
        }
        async with self.client.post("/v1/agents", json=data) as response:
            result = await response.json()
            self.assertEqual(response.status, status, result)
            self.assertNotIn("private-", json.dumps(result))
            if status == 200:
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                return result
            return result["error"]

    async def state(self, **query):
        async with self.client.get("/v1/agents", params=query) as response:
            self.assertEqual(response.status, 200)
            data = await response.json()
            self.assertNotIn("private-", json.dumps(data))
            return data

    async def ready(self, agent, state="idle", turn=0):
        query = {"id": agent}
        async with asyncio.timeout(5):
            while True:
                data = await self.state(**query)
                row = next(a for a in data["agents"] if a["id"] == agent)
                if row["state"] == state and row["turn"] == turn:
                    return row | data["detail"]
                self.assertNotIn(row["state"], ("ended", "failed"), row)
                query["since"] = str(data["revision"])

    async def token(self, profile="Saved"):
        result = await self.post(profile=profile)
        return result["sessions"][0]["token"]

    async def restore(self, profile="Saved"):
        created = await self.post(
            "restore", profile=profile, token=await self.token(profile)
        )
        return created["id"]

    async def test_restart_requires_fresh_discovery_without_ade_history_files(self):
        token = await self.token()
        first = await self.post("create")
        await self.ready(first["id"])
        await self.client.close()
        await self.stop_host()
        self.assertEqual(list(self.root.iterdir()), [self.root / "state"])
        await self.start_host()
        self.assertEqual((await self.state())["agents"], [])
        self.assertEqual(await self.post("restore", status=409, token=token), "stale")
        restored = await self.restore()
        self.assertNotEqual(restored, first["id"])
        self.assertEqual(
            (await self.ready(restored))["messages"][-1]["text"], "restored"
        )

    async def test_replacing_a_directory_invalidates_its_cursor_and_restore_token(self):
        path = self.root / "work"
        path.mkdir()
        page = await self.post(cwd=str(path))
        path.rename(self.root / "elsewhere")
        path.mkdir()
        self.assertEqual(
            await self.post(status=409, cwd=str(path), cursor=page["cursor"]), "stale"
        )
        self.assertEqual(
            await self.post(
                "restore", status=409, cwd=str(path), token=page["sessions"][0]["token"]
            ),
            "cwd_changed",
        )
        self.assertEqual((await self.state())["agents"], [])

    async def test_discovery_is_scoped_paginated_and_has_no_live_agent(self):
        self.assertTrue((await self.state())["capabilities"]["recovery"])
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        page = await self.post(cwd=str(alias))
        self.assertEqual(page["cwd"], self.cwd)
        self.assertEqual(len(page["sessions"]), 1)
        row = page["sessions"][0]
        self.assertTrue(row["token"])
        self.assertEqual(
            row,
            {
                "title": "Saved review",
                "updated_at": "2026-12-20T09:30:00+00:00",
                "token": row["token"],
                "active": False,
            },
        )
        self.assertTrue(page["cursor"])
        second = await self.post(cursor=page["cursor"])
        self.assertIsNone(second["cursor"])
        self.assertEqual(second["sessions"][0]["title"], "Earlier thread")
        self.assertEqual((await self.post(profile="empty"))["sessions"], [])
        self.assertEqual((await self.state())["agents"], [])
        self.assertEqual(
            await self.post(status=409, cursor=page["cursor"], profile="Alias"), "stale"
        )
        self.assertEqual(await self.post(status=409, cursor=row["token"]), "stale")
        self.assertEqual(
            await self.post("restore", status=409, token=page["cursor"]), "stale"
        )
        self.assertEqual(
            await self.post("restore", status=409, token="private-adapter-session"),
            "stale",
        )
        for action in ("discover", "restore"):
            self.assertEqual(await self.post(action, status=400, cwd=""), "invalid_cwd")

    async def test_replay_only_becomes_visible_when_complete_then_accepts_new_turn(
        self,
    ):
        agent = await self.restore("count")
        row = await self.ready(agent)
        self.assertEqual(row["name"], "count")
        self.assertEqual(row["permissions"], [])
        self.assertEqual(row["reports"], 0)
        self.assertIsNone(row["delegated_to"])
        self.assertEqual(
            row["messages"],
            [
                {"kind": "user", "text": "Check the patch"},
                {
                    "kind": "tool",
                    "status": "completed",
                    "text": "Read file",
                    "detail": "",
                },
                {"kind": "agent", "text": "Checked ✓"},
                {"kind": "status", "text": "restored"},
            ],
        )
        self.assertEqual(
            (self.root / "calls").read_text().splitlines(),
            ["initialize", "session/list", "initialize", "session/load"],
        )
        await self.post(
            "reply", id=agent, permission="old-request", option="yes", status=409
        )
        await self.post("prompt", id=agent, turn=0, text="Continue")
        done = await self.ready(agent, turn=1)
        self.assertEqual(
            done["messages"][-1], {"kind": "agent", "text": "Echo: Continue"}
        )
        self.assertEqual((self.root / "calls").read_text().count("session/prompt"), 1)

    async def test_scoped_expiring_handles_reject_directory_substitution(self):
        page = await self.post()
        token = page["sessions"][0]["token"]
        other = self.root / "other"
        other.mkdir()
        self.assertEqual(
            await self.post(status=409, cwd=str(other), cursor=page["cursor"]), "stale"
        )
        self.assertEqual(
            await self.post("restore", status=409, cwd=str(other), token=token), "stale"
        )
        self.assertEqual(
            await self.post("restore", status=409, profile="Alias", token=token),
            "stale",
        )
        # Handles also expire when the bounded page cache evicts a result.
        for _ in range(16):
            await self.post(profile="empty")
        self.assertEqual(await self.post("restore", status=409, token=token), "stale")
        self.assertEqual((await self.state())["agents"], [])

    async def test_idempotent_requests_and_concurrent_ownership(self):
        key = uuid.uuid4().hex
        args = {"profile": "count", "key": key}
        page, repeated = await asyncio.gather(self.post(**args), self.post(**args))
        self.assertEqual(page, repeated)
        self.assertEqual((self.root / "calls").read_text().count("session/list"), 1)
        self.assertEqual(await self.post("create", status=409, **args), "stale")
        other = await self.token("count")
        params = {
            "profile": "count",
            "token": page["sessions"][0]["token"],
            "key": uuid.uuid4().hex,
            "name": "Recovered",
        }
        a, b = await asyncio.gather(
            self.post("restore", **params), self.post("restore", **params)
        )
        self.assertEqual(a, b)
        self.assertEqual(a["name"], "Recovered")
        self.assertEqual(
            await self.post("restore", status=409, profile="count", token=other),
            "already_active",
        )
        await self.ready(a["id"])
        self.assertEqual(
            await self.post(
                "restore", status=409, profile="count", token=params["token"]
            ),
            "stale",
        )
        self.assertEqual(len((await self.state())["agents"]), 1)
        self.assertEqual((self.root / "calls").read_text().count("session/load"), 1)

    async def test_an_existing_session_is_not_taken_over_even_through_a_profile_alias(
        self,
    ):
        ticket = await self.token("Alias")
        existing = await self.post("create")
        await self.ready(existing["id"])
        page = await self.post(profile="Alias")
        self.assertTrue(page["sessions"][0]["active"])
        self.assertIsNone(page["sessions"][0]["token"])
        self.assertEqual(
            await self.post("restore", status=409, profile="Alias", token=ticket),
            "already_active",
        )

    async def test_provider_capabilities_and_history_failures(self):
        for profile, error in (
            ("no-list", "history_unsupported"),
            ("no-load", "history_unsupported"),
            ("malformed", "history_unavailable"),
            ("auth", "auth_required"),
        ):
            self.assertEqual(await self.post(status=409, profile=profile), error)
        self.assertFalse((await self.state())["agents"])
        token = await self.token("changed")
        (self.root / "changed").touch()
        changed = await self.post("restore", profile="changed", token=token)
        self.assertEqual(
            (await self.ready(changed["id"], "failed"))["error"], "history_unsupported"
        )
        failed = await self.ready(await self.restore("gone"), "failed")
        self.assertEqual(failed["error"], "history_unavailable")
        self.assertEqual(failed["messages"], [])

    async def test_incomplete_tools_and_transcript_budget(self):
        row = await self.ready(await self.restore("long"))
        tools = [m for m in row["messages"] if m["kind"] == "tool"]
        self.assertEqual(
            [m["status"] for m in tools], ["completed", "interrupted", "interrupted"]
        )
        large = await self.ready(await self.restore("large"))
        self.assertTrue(large["truncated"])
        self.assertLessEqual(sum(len(m["text"]) for m in large["messages"]), 128 << 10)
        self.assertTrue(large["messages"][-2]["text"].endswith("last line"))

    async def test_probe_timeout_reaps_its_process(self):
        self.assertEqual(await self.post(status=409, profile="hang"), "startup_timeout")
        self.assertTrue((self.root / "closed").exists())
        self.assertFalse((await self.state())["agents"])

    async def wait_file(self, name):
        async with asyncio.timeout(3):
            while not (self.root / name).exists():
                await asyncio.sleep(0.02)

    async def test_disconnected_discovery_reaps_only_the_temporary_process(self):
        active = await self.post("create")
        await self.ready(active["id"])
        query = asyncio.create_task(self.post(profile="hang"))
        await self.wait_file("listing")
        query.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await query
        await self.wait_file("closed")
        await self.post("prompt", id=active["id"], turn=0, text="Still live")
        await self.ready(active["id"], turn=1)

    async def test_host_shutdown_does_not_wait_for_slow_history(self):
        query = asyncio.create_task(self.post(profile="hang", status=409))
        await self.wait_file("listing")
        async with asyncio.timeout(3):
            await self.stop_host()
            with self.assertRaises(ServerDisconnectedError):
                await query
        self.assertTrue((self.root / "closed").exists())

    async def test_gateway_propagates_cancelled_browser_lookup(self):
        socket = await self.enterAsyncContext(
            host_at(self.root / "host", self.root / "absent", self.profiles)
        )

        # TestServer opts in to cancellation on disconnect. Production uses
        # AppRunner's default, where a handler can outlive the browser.
        async def authorized(request):
            request[AUTHORIZED] = lambda: True
            return await agents.handle(request, evidence=None)

        app = web.Application()
        app[REGISTRY] = ade_registry(self.root, socket)
        app.router.add_post("/api/ade/{host}/agents", authorized)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        gateway_socket = self.root / "gateway.sock"
        await web.UnixSite(runner, str(gateway_socket)).start()
        client = await self.enterAsyncContext(
            ClientSession(connector=UnixConnector(gateway_socket))
        )
        data = {
            "action": "discover",
            "key": uuid.uuid4().hex,
            "profile": "hang",
            "cwd": self.cwd,
        }
        query = asyncio.create_task(
            client.post("http://localhost/api/ade/studio/agents", json=data)
        )
        await self.wait_file("listing")
        query.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await query
        await self.wait_file("closed")
