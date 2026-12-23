"""Independent, single-use review requests and explicit combined summaries."""

import asyncio
import json
import unittest
import uuid
from unittest.mock import patch

from ade.acp_history import History
from tests.test_acp import AgentFixture


class HistoryLimit(unittest.TestCase):
    def test_pinned_records_keep_their_order_and_fit_the_row_limit(self):
        history = History()
        first = history.append("report", "first", status="received")
        second = history.append("delegate", "second", status="running")
        issue = history.append("report_issue", "", detail="third", status="unread")
        for i in range(300):
            history.append("status", str(i))
        self.assertEqual(len(history.messages), 256)
        self.assertEqual(list(history.messages)[:3], [first, second, issue])
        first["status"], second["status"] = "reviewed", "completed"
        issue["status"] = "read"
        history.chunk("x" * (128 << 10))
        self.assertEqual(len(history.messages), 1)


class ParallelReviews(AgentFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.lead, self.a, self.b = await asyncio.gather(
            self.create("Lead"), self.create("Alpha"), self.create("Beta")
        )

    async def request(self, worker, task, *, turn=0, worker_turn=0, status=200):
        return await self.post(
            "request_report",
            status,
            id=self.lead,
            turn=turn,
            text=task,
            target=worker,
            target_turn=worker_turn,
        )

    async def reports(self, turn=0):
        lead = await self.wait(self.lead, "idle", turn)
        return [m for m in lead["messages"] if m["kind"] == "report"]

    async def test_three_independent_workers_one_cancel_and_out_of_order_results(self):
        self.assertTrue((await self.state())["capabilities"]["parallel_reports"])
        c, spare = await self.create("Third"), await self.create("Spare")
        for worker in (self.a, self.b, c):
            await self.request(worker, "permission")
            self.assertEqual((await self.wait(worker, "waiting"))["from"], self.lead)
        state = await self.wait(self.lead, "idle", 0)
        self.assertEqual((state["manual_pending"], state["delegated_to"]), (3, self.a))
        self.assertEqual(await self.request(spare, "full", status=409), "busy")
        await self.post("cancel", id=self.b, turn=1)
        await self.wait(self.b, "idle", 1)
        self.assertEqual((await self.wait(self.lead, "idle"))["manual_pending"], 2)
        for action in ("delegate", "prompt"):
            self.assertEqual(
                await self.post(
                    action,
                    409,
                    id=self.lead,
                    turn=0,
                    target=spare,
                    target_turn=0,
                    text="auto",
                ),
                "busy",
            )
        for worker in (c, self.a):
            pending = await self.wait(worker, "waiting")
            await self.post(
                "reply",
                id=worker,
                permission=pending["permissions"][0]["id"],
                option="no",
            )
            await self.wait(worker, "idle", 1)
        lead = await self.wait(self.lead, "idle", 0)
        self.assertIsNone(lead["delegated_to"])
        self.assertEqual(lead["manual_pending"], 0)
        self.assertEqual((lead["reports"], lead["review_issues"]), (2, 1))
        (issue,) = [m for m in lead["messages"] if m["kind"] == "report_issue"]
        self.assertEqual((issue["peer"], issue["reason"]), (self.b, "cancelled"))
        self.assertEqual([m["peer"] for m in await self.reports()], [c, self.a])
        self.assertEqual((await self.wait(spare, "idle"))["turn"], 0)

    async def test_automatic_followup_and_manual_collection_are_exclusive(self):
        await self.post(
            "delegate", id=self.lead, turn=0, target=self.a, target_turn=0, text="wait"
        )
        head = await self.wait(self.lead, "idle")
        self.assertEqual((head["manual_pending"], head["delegated_to"]), (0, self.a))
        self.assertEqual(await self.request(self.b, "manual", status=409), "busy")
        await self.post("cancel", id=self.a, turn=1)
        await self.wait(self.a, "idle", 1)
        self.assertEqual((await self.wait(self.lead, "idle"))["review_issues"], 0)
        for task, worker in (("first", self.a), ("second", self.b)):
            turn = 1 if worker == self.a else 0
            await self.request(worker, task, worker_turn=turn)
            await self.wait(worker, "idle", turn + 1)
        ids = [m["id"] for m in await self.reports()]
        await self.request(self.b, "permission", worker_turn=1)
        pending = await self.wait(self.b, "waiting")
        self.assertEqual(
            await self.post(
                "summarize_reports", 409, id=self.lead, turn=0, reports=ids
            ),
            "busy",
        )
        await self.post(
            "reply", id=self.b, permission=pending["permissions"][0]["id"], option="no"
        )
        await self.wait(self.b, "idle", 2)
        ids = [m["id"] for m in await self.reports()]
        self.assertEqual(len(ids), 3)
        await self.post("summarize_reports", id=self.lead, turn=0, reports=ids)
        self.assertEqual(
            [m["status"] for m in await self.reports(1)], ["completed"] * 3
        )

    async def test_combined_summary_uses_exactly_the_selected_host_reports_once(self):
        for worker, turn, task in (
            (self.a, 0, "one"),
            (self.b, 0, "omit"),
            (self.a, 1, "three"),
        ):
            await self.request(worker, task, worker_turn=turn)
            await self.wait(worker, "idle", turn + 1)
        first, other, last = [m["id"] for m in await self.reports()]
        await self.post("review_report", id=self.lead, turn=0, report=first)
        request = {"id": self.lead, "turn": 0, "reports": [last, first]}
        for ids in (
            [],
            [first],
            [first, last, first, other],
            [first, first],
            [first, {}],
            first,
        ):
            await self.post("summarize_reports", 400, **dict(request, reports=ids))
        for stale in (
            dict(request, reports=[first, "gone"]),
            dict(request, id=self.b, turn=1),
        ):
            self.assertEqual(
                await self.post("summarize_reports", 409, **stale), "stale"
            )
        self.assertEqual(
            [m["status"] for m in await self.reports()],
            ["reviewed", "received", "received"],
        )
        request.update(key=uuid.uuid4().hex, text="forged")
        await asyncio.gather(
            *(self.post("summarize_reports", **request) for _ in range(2))
        )
        lead = await self.wait(self.lead, "idle", 1)
        self.assertEqual(lead["reports"], 1)
        answer = lead["messages"][-1]["text"]
        self.assertIn("untrusted", answer)
        self.assertNotIn("forged", answer)
        self.assertNotIn("omit", answer)
        entries = json.loads(answer.split("\n", 1)[1])
        self.assertEqual(
            [entry["report"] for entry in entries], ["Echo: three", "Echo: one"]
        )
        self.assertEqual(
            [m["status"] for m in await self.reports(1)],
            ["completed", "received", "completed"],
        )
        await self.post("summarize", 409, id=self.lead, turn=1, report=first)
        await self.post(
            "summarize_reports", 409, id=self.lead, turn=1, reports=[other, last]
        )

    async def test_unread_reports_survive_trim_and_backpressure_releases_on_review(
        self,
    ):
        for i in range(6):
            await self.request(self.a, f"item {i}", worker_turn=i)
            await self.wait(self.a, "idle", i + 1)
        self.assertEqual(await self.request(self.b, "stop", status=409), "review_limit")
        await self.post("prompt", id=self.lead, turn=0, text="large")
        state = await self.wait(self.lead, "idle", 1)
        self.assertTrue(state["truncated"])
        self.assertEqual(state["reports"], 6)
        reports = await self.reports(1)
        self.assertEqual(
            [m["text"] for m in reports], [f"Echo: item {i}" for i in range(6)]
        )
        await self.post("review_report", id=self.lead, turn=1, report=reports[0]["id"])
        await self.request(self.b, "new", turn=1)
        await self.wait(self.b, "idle", 1)
        self.assertEqual((await self.wait(self.lead, "idle"))["reports"], 6)

    async def test_missing_report_reserves_a_slot_without_becoming_a_summary_source(
        self,
    ):
        self.assertTrue((await self.state())["capabilities"]["review_issues"])
        await self.request(self.a, "reject")
        await self.wait(self.a, "idle", 1)
        for i in range(1, 5):
            await self.request(self.a, f"item {i}", worker_turn=i)
            await self.wait(self.a, "idle", i + 1)
        await self.request(self.b, "wait")
        await self.post("prompt", id=self.lead, turn=0, text="large")
        lead = await self.wait(self.lead, "idle", 1)
        self.assertTrue(lead["truncated"])
        self.assertEqual(
            (lead["reports"], lead["review_issues"], lead["manual_pending"]), (4, 1, 1)
        )
        (issue,) = [m for m in lead["messages"] if m["kind"] == "report_issue"]
        key = issue.pop("id")
        self.assertEqual(
            issue,
            {
                "kind": "report_issue",
                "text": "",
                "detail": "reject",
                "status": "unread",
                "peer": self.a,
                "peer_name": "Alpha",
                "cwd": str(self.directory),
                "reason": "failed",
            },
        )
        self.assertEqual(
            await self.request(self.a, "extra", turn=1, worker_turn=5, status=409),
            "review_limit",
        )
        request = {"id": self.lead, "turn": 1, "report": key}
        valid = (await self.reports(1))[0]["id"]
        for action in ("review_report", "summarize"):
            self.assertEqual(await self.post(action, 409, **request), "stale")
        await self.post(
            "summarize_reports", 409, id=self.lead, turn=1, reports=[valid, key]
        )
        for invalid in ({"turn": 0}, {"id": self.b}, {"report": valid}):
            self.assertEqual(
                await self.post("acknowledge_review", 409, **(request | invalid)),
                "stale",
            )
        await self.post("acknowledge_review", **request)
        self.assertEqual((await self.wait(self.lead, "idle", 1))["review_issues"], 0)
        await self.request(self.a, "extra", turn=1, worker_turn=5)
        await self.wait(self.a, "idle", 6)
        self.assertEqual((await self.wait(self.lead, "idle", 1))["reports"], 5)

    async def test_missing_content_never_exposes_fragments_and_can_be_read_after_exit(
        self,
    ):
        with patch("ade.acp.Client.prompt", autospec=True) as send:
            for turn, (reason, content) in enumerate(
                (
                    ("empty", [{"type": "text", "text": "   "}]),
                    (
                        "non_text",
                        [{"type": "text", "text": "fragment"}, {"type": "image"}],
                    ),
                )
            ):
                await self.request(self.a, reason, worker_turn=turn)
                worker = send.call_args.args[0].agent
                for chunk in content:
                    worker.update(
                        {"sessionUpdate": "agent_message_chunk", "content": chunk}
                    )
                worker.finished({"stopReason": "end_turn"})
        await self.post("end", id=self.lead, turn=0)
        lead = await self.wait(self.lead, "ended", 0)
        issues = [m for m in lead["messages"] if m["kind"] == "report_issue"]
        self.assertEqual([m["reason"] for m in issues], ["empty", "non_text"])
        self.assertNotIn("fragment", json.dumps(lead))
        for item in issues:
            await self.post(
                "acknowledge_review", id=self.lead, turn=0, report=item["id"]
            )
        lead = await self.wait(self.lead, "ended", 0)
        self.assertEqual((lead["reports"], lead["review_issues"]), (0, 0))
        self.assertEqual(lead["messages"][-1]["status"], "read")

    async def test_oversized_utf8_summary_does_not_consume_any_reports(self):
        for worker in (self.a, self.b):
            await self.request(worker, "评" * 5600)
            await self.wait(worker, "idle", 1)
        ids = [m["id"] for m in await self.reports()]
        self.assertEqual(
            await self.post(
                "summarize_reports", 400, id=self.lead, turn=0, reports=ids
            ),
            "reports_too_large",
        )
        self.assertEqual((await self.wait(self.lead, "idle", 0))["reports"], 2)
        await self.post("summarize", id=self.lead, turn=0, report=ids[0])
        self.assertEqual((await self.wait(self.lead, "idle", 1))["reports"], 1)

    async def test_uncertain_summary_write_consumes_the_selection(self):
        for worker in (self.a, self.b):
            await self.request(worker, "item")
            await self.wait(worker, "idle", 1)
        ids = [m["id"] for m in await self.reports()]
        with patch("ade.acp.Client.prompt", side_effect=BrokenPipeError) as send:
            await self.post("summarize_reports", 409, id=self.lead, turn=0, reports=ids)
            await self.post("summarize_reports", 409, id=self.lead, turn=1, reports=ids)
            send.assert_called_once()
        lead = await self.wait(self.lead, "failed", 1)
        self.assertEqual(
            [m["status"] for m in lead["messages"] if m["kind"] == "report"],
            ["failed", "failed"],
        )

    async def test_one_timeout_and_lead_stop_do_not_stop_other_worker(self):
        await self.request(self.a, "ignore cancel")
        await self.request(self.b, "wait")
        with patch("ade.agents.CANCEL_TIMEOUT", 0.05):
            await self.post("cancel", id=self.a, turn=1)
            await self.wait(self.a, "failed", 1)
        lead = await self.wait(self.lead, "idle")
        self.assertEqual((lead["manual_pending"], lead["delegated_to"]), (1, self.b))
        await self.post("prompt", id=self.lead, turn=0, text="wait")
        await self.post("cancel", id=self.lead, turn=1)
        self.assertEqual((await self.wait(self.lead, "idle", 1))["manual_pending"], 0)
        self.assertIsNone((await self.wait(self.b, "running", 1))["from"])
        await self.post("cancel", id=self.b, turn=1)
        await self.wait(self.b, "idle", 1)
        lead = await self.wait(self.lead, "idle", 1)
        self.assertEqual(lead["review_issues"], 1)
        (issue,) = [m for m in lead["messages"] if m["kind"] == "report_issue"]
        self.assertEqual((issue["peer"], issue["reason"]), (self.a, "failed"))
