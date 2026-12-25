"""Exercise the host through HTTP with actual offline ACP/MCP subprocesses."""

import asyncio
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from ade.agents import install


class AgentFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = Path(
            self.enterContext(tempfile.TemporaryDirectory())
        ).resolve()
        fake = [sys.executable, "-I", str(Path(__file__).with_name("fake_acp.py"))]
        app = web.Application()
        self.store = install(
            app,
            {
                "Echo": fake,
                "Missing": [str(self.directory / "missing")],
                "Auth": [*fake, "auth"],
                "Unsupported": [*fake, "unsupported"],
                "Tree": [*fake, "tree"],
            },
            self.directory,
        )
        self.client = await self.enterAsyncContext(TestClient(TestServer(app)))

    async def state(self, agent=None, since=None):
        options = {}
        if agent:
            options["id"] = agent
        if since is not None:
            options["since"] = str(since)
        res = await self.client.get("/v1/agents", params=options)
        self.assertEqual(res.status, 200)
        return await res.json()

    async def wait(self, agent, state, turn=None):
        revision = None
        async with asyncio.timeout(5):
            while True:
                snapshot = await self.state(agent, revision)
                row = next(a for a in snapshot["agents"] if a["id"] == agent)
                if (turn is None or row["turn"] == turn) and row["state"] == state:
                    return row | snapshot["detail"]
                self.assertNotIn(row["state"], ["ended", "failed"], row)
                revision = snapshot["revision"]

    async def post(self, action, status=200, **data):
        data.setdefault("key", uuid.uuid4().hex)
        res = await self.client.post("/v1/agents", json=dict(data, action=action))
        self.assertEqual(res.status, status, await res.text())
        reply = await res.json()
        return reply.get("id" if status == 200 else "error")

    async def create(self, name="Test", profile="Echo", key=None):
        value = await self.post(
            "create",
            profile=profile,
            name=name,
            cwd=str(self.directory),
            key=key or uuid.uuid4().hex,
        )
        if profile == "Echo":
            await self.wait(value, "idle")
        return value


class AgentTests(AgentFixture):
    async def test_stream_delta_requires_an_intact_served_revision(self):
        key = await self.create()
        agent = self.store.agents[key]
        await self.post("prompt", id=key, turn=0, text="wait")
        async with asyncio.timeout(5):
            while not agent.history.stream:
                await self.store.changed.wait()

        def chunk(text):
            agent.update(
                {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": text},
                }
            )

        async def read(base, tail="1"):
            res = await self.client.get(
                "/v1/agents",
                params={
                    "id": key,
                    "detail_since": str(base),
                    "tail": tail,
                },
            )
            return (await res.json())["detail"]

        first = (await self.state(key))["agents"][0]["revision"]
        chunk("🧭")
        second = agent.revision
        self.assertEqual((await read(first))["append"], "🧭")
        chunk("中文")
        delta = await read(first)
        self.assertNotIn("messages", delta)
        self.assertEqual((delta["base"], delta["append"]), (first, "🧭中文"))
        self.assertEqual((await read(second))["append"], "中文")
        for full in (await read(first, "0"), await read(first - 1)):
            self.assertEqual(full["messages"][-1]["text"], "Waiting🧭中文")
        chunk("x" * (128 << 10))
        trimmed = await read(first)
        self.assertTrue(trimmed["truncated"])
        self.assertEqual(trimmed["messages"][-1]["text"], "x" * (128 << 10))
        base = agent.revision
        agent.update({"sessionUpdate": "tool_call", "toolCallId": "x", "title": "Read"})
        self.assertEqual((await read(base))["messages"][-1]["kind"], "tool")

    async def test_lookup_start_checks_the_full_receipt_without_recreating(self):
        intent = {
            "key": uuid.uuid4().hex,
            "profile": "Echo",
            "cwd": str(self.directory),
        }
        self.assertEqual(
            await self.post("lookup_start", 409, **intent), "unknown_start"
        )
        agent = await self.post("create", **intent)
        await self.wait(agent, "idle")
        before = await self.state(agent)
        for mismatch in (
            {"key": uuid.uuid4().hex},
            {"cwd": str(self.directory.parent)},
            {"profile": "Missing"},
        ):
            self.assertEqual(
                await self.post("lookup_start", 409, **(intent | mismatch)),
                "unknown_start",
            )
        self.assertEqual(await self.post("lookup_start", **intent), agent)
        self.assertEqual(await self.state(agent), before)
        await self.post("end", id=agent, turn=0)
        await self.post("remove", id=agent, turn=0)
        self.assertEqual(
            await self.post("lookup_start", 404, **intent), "unknown_agent"
        )
        self.assertFalse((await self.state())["agents"])

    async def check_receipt(self, action, data, name, mismatches):
        before = await self.state(data["id"])
        cached = list(self.store.actions.items())
        lookup = "lookup_" + action
        with patch.object(self.store, "act") as dispatch:
            for mismatch in mismatches:
                self.assertEqual(
                    await self.post(lookup, 409, **(data | mismatch)), "unknown_action"
                )
            for _ in range(2):
                res = await self.client.post(
                    "/v1/agents", json=dict(data, action=lookup)
                )
                self.assertEqual(res.status, 200)
                self.assertEqual(res.headers["Cache-Control"], "no-store")
                self.assertEqual(await res.json(), {"id": data["id"], "name": name})
            dispatch.assert_not_called()
        self.assertEqual(list(self.store.actions.items()), cached)
        self.assertEqual(await self.state(data["id"]), before)

    async def test_grant_and_delegation_receipts_bind_peer_and_turns(self):
        self.assertTrue((await self.state())["capabilities"]["action_receipts"])
        lead, worker = await self.create("Lead"), await self.create("Worker")
        receipts = {}
        # The grant goes unused, delegate produces an automatic summary,
        # and request_report leaves the lead's turn unchanged.
        for action, turn, target_turn in (
            ("prompt", 0, 0),
            ("delegate", 1, 0),
            ("request_report", 2, 1),
        ):
            data = {
                "key": uuid.uuid4().hex,
                "id": lead,
                "turn": turn,
                "target": worker,
                "target_turn": target_turn,
                "text": " review ",
            }
            await self.post(action, **data)
            receipts[action] = data
            if action == "request_report":
                await self.wait(worker, "idle", target_turn + 1)
            else:
                await self.wait(lead, "idle", turn + 1)
        await self.post("end", id=worker, turn=2)
        await self.post("remove", id=worker, turn=2)
        for action, data in receipts.items():
            await self.check_receipt(
                action,
                data,
                "Lead",
                [
                    {"key": uuid.uuid4().hex},
                    {"id": worker},
                    {"target": lead},
                    {"turn": data["turn"] + 1},
                    {"target_turn": data["target_turn"] + 1},
                    {"text": "review"},
                    {"extra": True},
                ],
            )
        self.assertEqual(
            await self.post("lookup_delegate", 409, **receipts["prompt"]),
            "unknown_action",
        )

    async def test_reply_receipts_preserve_null_and_child_permissions(self):
        agent = await self.create()
        for turn, message in enumerate(("permission", "permission child")):
            await self.post("prompt", id=agent, turn=turn, text=message)
            pending = await self.wait(agent, "waiting")
            data = {
                "key": uuid.uuid4().hex,
                "id": agent,
                "permission": pending["permissions"][0]["id"],
                "option": None,
            }
            if turn:
                data.update(child=True, option="yes")
            await self.post("reply", **data)
            await self.wait(agent, "idle", turn + 1)
            await self.check_receipt(
                "reply",
                data,
                "Test",
                [{"permission": "other"}, {"option": "no"}, {"child": False}],
            )
            data.pop("child" if turn else "option")
            self.assertEqual(
                await self.post("lookup_reply", 409, **data), "unknown_action"
            )

    async def test_prompt_receipt_requires_a_live_cache_entry(self):
        agent = await self.create()
        data = {"key": uuid.uuid4().hex, "id": agent, "turn": 0, "text": "once"}
        self.assertEqual(
            await self.post("lookup_prompt", 409, **data), "unknown_action"
        )
        with patch("ade.agents.MAX_ACTIONS", 1):
            await self.post("prompt", **data)
            await self.wait(agent, "idle", 1)
            await self.check_receipt("prompt", data, "Test", [{"target": None}])
            query = dict(data, action="lookup_prompt")
            res = await self.client.post("/v1/review-summary", json=query)
            self.assertEqual(res.status, 400)
            fresh = web.Application()
            install(fresh, {}, self.directory)
            async with TestClient(TestServer(fresh)) as client:
                res = await client.post("/v1/agents", json=query)
                self.assertEqual(res.status, 409)
                self.assertEqual(await res.json(), {"error": "unknown_action"})
            await self.post("prompt", id=agent, turn=1, text="new turn")
            await self.wait(agent, "idle", 2)
            self.assertEqual(
                await self.post("lookup_prompt", 409, **data), "unknown_action"
            )

    async def test_startup_validation_and_missing_agent(self):
        listing = await self.state("removed")
        self.assertIsNone(listing["detail"])
        self.assertIn("Echo", listing["profiles"])
        self.assertNotIn(sys.executable, json.dumps(listing))
        for name, code in (
            ("Missing", "launch_failed"),
            ("Auth", "auth_required"),
            ("Unsupported", "unsupported"),
        ):
            agent = await self.create(profile=name)
            self.assertEqual((await self.wait(agent, "failed"))["error"], code)
        bad = await self.post(
            "create", profile="No", cwd=str(self.directory), status=400
        )
        self.assertEqual(bad, "unknown_profile")
        for path in ("relative", "/missing\0", str(self.directory / "missing")):
            self.assertEqual(
                await self.post("create", profile="Echo", cwd=path, status=400),
                "invalid_cwd",
            )

    async def test_unique_default_name_and_repeated_create(self):
        data = {"action": "create", "profile": "Echo", "cwd": str(self.directory)}
        await self.create("Echo")
        data["key"] = uuid.uuid4().hex
        result = await (await self.client.post("/v1/agents", json=data)).json()
        self.assertEqual(result["name"], "Echo 2")
        repeated = await (await self.client.post("/v1/agents", json=data)).json()
        self.assertEqual(repeated, result)
        self.assertEqual(len((await self.state())["agents"]), 2)

    async def test_delivery_is_single_use_and_bound_to_a_turn(self):
        key = uuid.uuid4().hex
        a = await self.create(key=key)
        self.assertEqual(a, await self.create(key=key))
        b = await self.create()
        action = {"id": a, "turn": 0, "text": "试试 ✅", "key": uuid.uuid4().hex}
        self.assertEqual(
            await asyncio.gather(
                self.post("prompt", **action), self.post("prompt", **action)
            ),
            [a, a],
        )
        self.assertEqual(
            await self.post("prompt", **dict(action, id=b), status=409), "stale"
        )
        row = await self.wait(a, "idle", 1)
        self.assertEqual(
            [m["text"] for m in row["messages"]], ["试试 ✅", "Echo: 试试 ✅"]
        )
        self.assertEqual((await self.wait(b, "idle"))["messages"], [])
        await self.post("end", id=a, turn=0, status=409)
        await self.post("end", id=a, turn=1)
        await self.wait(a, "ended")
        await self.post("remove", id=a, turn=1)
        self.assertIsNone((await self.state(a))["detail"])

    async def test_permission_two_devices_and_cancel(self):
        a = await self.create()
        await self.post("prompt", id=a, turn=0, text="permission")
        pending = await self.wait(a, "waiting")
        p = pending["permissions"][0]
        self.assertIn("example.txt", p["detail"])
        self.assertEqual([o["id"] for o in p["options"]], ["yes", "no"])
        await self.post("reply", id=a, permission=p["id"], option="all", status=400)
        await self.post("reply", id=a, permission=p["id"], option="yes")
        await self.post("reply", id=a, permission=p["id"], option="no", status=409)
        done = await self.wait(a, "idle", 1)
        self.assertEqual(done["messages"][-1]["text"], "Allowed")
        self.assertEqual(done["messages"][-3]["status"], "completed")
        self.assertEqual(done["messages"][-2]["kind"], "permission")
        self.assertEqual(done["messages"][-2]["status"], "allow_once")
        self.assertIn("example.txt", done["messages"][-2]["detail"])
        await self.post("prompt", id=a, turn=1, text="permission")
        again = await self.wait(a, "waiting")
        self.assertNotEqual(again["permissions"][0]["id"], p["id"])
        await self.post("cancel", id=a, turn=2)
        result = await self.wait(a, "idle", 2)
        self.assertFalse(result["permissions"])
        self.assertEqual(result["messages"][-1]["text"], "cancelled")
        self.assertEqual(result["messages"][-2]["status"], "cancelled")
        self.assertEqual(result["messages"][-3]["status"], "cancelled")

    async def test_large_proposal_can_only_be_rejected(self):
        a = await self.create()
        await self.post("prompt", id=a, turn=0, text="permission large")
        pending = await self.wait(a, "waiting")
        p = pending["permissions"][0]
        self.assertEqual(p["title"], "Write file")
        self.assertTrue(p["detail"].endswith("…"))
        self.assertEqual([o["id"] for o in p["options"]], ["no"])
        await self.post("reply", id=a, permission=p["id"], option="yes", status=400)
        await self.post("reply", id=a, permission=p["id"], option=None)
        await self.wait(a, "idle", 1)

    async def test_explicit_delegate_and_report(self):
        lead, worker = await asyncio.gather(self.create("Lead"), self.create("Worker"))
        await self.post(
            "delegate", id=lead, turn=0, target=worker, target_turn=0, text="permission"
        )
        pending = await self.wait(worker, "waiting")
        self.assertEqual(pending["from"], lead)
        self.assertEqual((await self.wait(lead, "idle"))["delegated_to"], worker)
        await self.post("prompt", id=lead, turn=0, text="chat")
        await self.wait(lead, "idle", 1)
        await self.post(
            "reply", id=worker, permission=pending["permissions"][0]["id"], option="no"
        )
        done = await self.wait(lead, "idle", 2)
        self.assertIsNone(done["delegated_to"])
        self.assertEqual(
            done["messages"][-2],
            {
                "kind": "report",
                "peer": worker,
                "peer_name": "Worker",
                "cwd": str(self.directory),
                "status": "completed",
                "text": "Rejected",
            },
        )
        self.assertIn("Rejected", done["messages"][-1]["text"])
        self.assertEqual(
            await self.post(
                "delegate",
                id=lead,
                turn=2,
                target=worker,
                target_turn=0,
                text="other",
                status=409,
            ),
            "stale",
        )

    async def test_manual_reports_remain_independent_until_explicit_summary(self):
        lead, worker = await self.create("Lead"), await self.create("Reviewer")
        self.assertTrue((await self.state())["capabilities"]["report_review"])
        for turn, task in enumerate(("first", "second")):
            await self.post(
                "request_report",
                id=lead,
                turn=0,
                text=task,
                target=worker,
                target_turn=turn,
            )
            await self.wait(worker, "idle", turn + 1)
        done = await self.wait(lead, "idle", 0)
        self.assertIsNone(done["delegated_to"])
        self.assertEqual(done["reports"], 2)
        first, second = [m for m in done["messages"] if m["kind"] == "report"]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["status"], "received")
        self.assertEqual(first["cwd"], str(self.directory))
        await self.post("review_report", id=lead, turn=0, report=first["id"])
        self.assertEqual((await self.wait(lead, "idle", 0))["reports"], 1)
        await self.post("end", id=worker, turn=2)
        await self.post("remove", id=worker, turn=2)
        request = {"id": lead, "turn": 0, "report": first["id"]}
        key = uuid.uuid4().hex
        for _ in range(2):
            await self.post("summarize", **request, key=key, text="wrong report")
        answer = (await self.wait(lead, "idle", 1))["messages"][-1]["text"]
        self.assertIn("Echo: first", answer)
        self.assertNotIn("second", answer)
        self.assertNotIn("wrong report", answer)
        for stale_turn in (0, 1):
            request["turn"] = stale_turn
            self.assertEqual(await self.post("summarize", 409, **request), "stale")

    async def test_manual_report_never_interrupts_a_turn(self):
        lead, worker = await self.create(), await self.create()
        await self.post("prompt", id=lead, turn=0, text="wait")
        await self.post(
            "request_report",
            id=lead,
            turn=1,
            text="review",
            target=worker,
            target_turn=0,
        )
        await self.wait(worker, "idle", 1)
        pending = await self.wait(lead, "running", 1)
        # The lead's own "Waiting" chunk can arrive after the report.
        (report,) = [m for m in pending["messages"] if m["kind"] == "report"]
        key = report["id"]
        self.assertEqual(
            await self.post("summarize", 409, id=lead, turn=1, report=key), "busy"
        )
        await self.post("cancel", id=lead, turn=1)
        self.assertEqual((await self.wait(lead, "idle", 1))["reports"], 1)
        self.assertEqual(
            await self.post("summarize", 409, id=worker, turn=1, report=key), "stale"
        )

    async def test_queued_report_and_cancel_without_resubmission(self):
        lead, worker = await asyncio.gather(self.create(), self.create())
        await self.post("prompt", id=lead, turn=0, text="wait")
        await self.post(
            "delegate", id=lead, turn=1, target=worker, target_turn=0, text="review"
        )
        await self.wait(worker, "idle", 1)
        queued = await self.wait(lead, "running", 1)
        self.assertIn("queued", [m.get("status") for m in queued["messages"]])
        await self.post("cancel", id=lead, turn=1)
        self.assertIsNone((await self.wait(lead, "idle", 1))["delegated_to"])
        await self.post(
            "delegate", id=lead, turn=1, target=worker, target_turn=1, text="permission"
        )
        pending = await self.wait(worker, "waiting", 2)
        await self.post("end", id=lead, turn=1)
        await self.post(
            "reply", id=worker, permission=pending["permissions"][0]["id"], option="no"
        )
        self.assertEqual(
            (await self.wait(worker, "idle", 2))["messages"][-1]["text"], "Rejected"
        )
        await self.wait(lead, "ended", 1)

    async def test_completed_report_waits_for_lead_then_starts_one_turn(self):
        lead, worker = await asyncio.gather(self.create(), self.create())
        await self.post(
            "delegate", id=lead, turn=0, target=worker, target_turn=0, text="permission"
        )
        awaiting = await self.wait(worker, "waiting")
        await self.post("prompt", id=lead, turn=0, text="permission")
        pending = await self.wait(lead, "waiting")
        await self.post(
            "reply", id=worker, permission=awaiting["permissions"][0]["id"], option="no"
        )
        await self.wait(worker, "idle")
        queued = await self.wait(lead, "waiting", 1)
        self.assertEqual(queued["messages"][-1]["status"], "queued")
        await self.post(
            "reply", id=lead, permission=pending["permissions"][0]["id"], option="yes"
        )
        done = await self.wait(lead, "idle", 2)
        reports = [m for m in done["messages"] if m["kind"] == "report"]
        self.assertEqual([m["status"] for m in reports], ["completed"])
        self.assertEqual(done["messages"][-2]["text"], "Allowed")
        self.assertIn("Rejected", done["messages"][-1]["text"])

    async def test_mcp_delegation_needs_one_explicit_grant(self):
        lead, worker = await asyncio.gather(self.create("Lead"), self.create("Worker"))
        await self.post("prompt", id=lead, turn=0, text="delegate review")
        self.assertEqual(
            (await self.wait(lead, "idle", 1))["messages"][-1]["text"], "Denied"
        )
        self.assertEqual((await self.wait(worker, "idle"))["turn"], 0)
        await self.post(
            "prompt",
            id=lead,
            turn=1,
            text="delegate review",
            target=worker,
            target_turn=0,
        )
        done = await self.wait(lead, "idle", 3)
        self.assertEqual((await self.wait(worker, "idle"))["turn"], 1)
        self.assertEqual(
            [x["text"] for x in done["messages"] if x["kind"] == "report"],
            ["Echo: review"],
        )

    async def test_mcp_cannot_dispatch_to_a_changed_peer(self):
        lead, worker = await asyncio.gather(self.create(), self.create())
        await self.post(
            "prompt",
            id=lead,
            turn=0,
            target=worker,
            target_turn=0,
            text="permission delegate",
        )
        pending = await self.wait(lead, "waiting")
        self.assertEqual(pending["grant_to"], worker)
        await self.post("prompt", id=worker, turn=0, text="another task")
        await self.wait(worker, "idle", 1)
        await self.post(
            "reply", id=lead, permission=pending["permissions"][0]["id"], option="yes"
        )
        denied = await self.wait(lead, "idle", 1)
        self.assertIsNone(denied["grant_to"])
        self.assertEqual(denied["messages"][-1]["text"], "Denied")
        self.assertEqual((await self.wait(worker, "idle"))["turn"], 1)

    async def test_cancel_revokes_grant_and_stops_at_one_hop(self):
        lead, worker, other = await asyncio.gather(
            self.create(), self.create(), self.create()
        )
        target = {"target": worker, "target_turn": 0}
        await self.post("prompt", id=lead, turn=0, text="wait", **target)
        self.assertEqual((await self.wait(lead, "running"))["grant_to"], worker)
        await self.post("cancel", id=lead, turn=1)
        self.assertIsNone((await self.wait(lead, "idle"))["grant_to"])
        await self.post("delegate", id=lead, turn=1, text="wait", **target)
        await self.wait(worker, "running", 1)
        for sender in (lead, worker):
            failure = await self.post(
                "delegate",
                id=sender,
                turn=1,
                target=other,
                target_turn=0,
                text="another",
                status=409,
            )
            self.assertEqual(failure, "busy")
        await self.post("cancel", id=worker, turn=1)
        await self.wait(worker, "idle")
        result = await self.wait(lead, "idle", 1)
        self.assertIsNone(result["delegated_to"])
        self.assertEqual(result["messages"][-1]["status"], "cancelled")
        self.assertEqual((await self.wait(other, "idle"))["turn"], 0)

    async def test_incomplete_report_is_kept_on_worker(self):
        lead, worker = await asyncio.gather(self.create(), self.create())
        await self.post(
            "delegate", id=lead, turn=0, target=worker, target_turn=0, text="large"
        )
        done = await self.wait(worker, "idle", 1)
        self.assertTrue(done["truncated"])
        self.assertEqual(len(done["messages"][-1]["text"]), 128 << 10)
        unchanged = await self.wait(lead, "idle", 0)
        self.assertIsNone(unchanged["delegated_to"])
        self.assertEqual(unchanged["messages"][-1]["status"], "failed")

    async def test_protocol_error_and_cancel_timeout(self):
        a = await self.create()
        await self.post("prompt", id=a, turn=0, text="malformed")
        self.assertEqual((await self.wait(a, "failed"))["error"], "protocol_error")
        b = await self.create()
        await self.post("prompt", id=b, turn=0, text="ignore cancel")
        with patch("ade.agents.CANCEL_TIMEOUT", 0.1):
            await self.post("cancel", id=b, turn=1)
        self.assertEqual((await self.wait(b, "failed"))["error"], "cancel_timeout")

    async def test_exit_does_not_replay(self):
        a = await self.create()
        await self.post("prompt", id=a, turn=0, text="exit")
        ended = await self.wait(a, "failed", 1)
        self.assertEqual(ended["error"], "disconnected")
        self.assertEqual(ended["messages"], [{"kind": "user", "text": "exit"}])

    async def test_shutdown_stops_helpers_and_cancels_pending_approval(self):
        a = await self.create(profile="Tree")
        await self.wait(a, "idle")
        await self.post("prompt", id=a, turn=0, text="permission")
        await self.wait(a, "waiting")
        reader, writer = await asyncio.open_unix_connection(
            next(self.directory.glob("ade-*/tools"))
        )
        try:
            # An unfinished tool request must not hold host shutdown open.
            async with asyncio.timeout(3):
                await self.client.close()
                await reader.read()
        finally:
            writer.close()
            await writer.wait_closed()
        self.assertTrue(await asyncio.to_thread((self.directory / "stopped").exists))
        self.assertFalse(list(self.directory.glob("ade-*")))
