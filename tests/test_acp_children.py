"""OpenCode's ACP v1 projected child sessions share the root sessionId."""

import json

from tests.test_acp import AgentFixture


class ChildTests(AgentFixture):
    async def test_only_root_text_reaches_report_and_child_approval_is_explicit(self):
        lead, worker = await self.create(), await self.create()
        await self.post(
            "request_report",
            id=lead,
            turn=0,
            target=worker,
            target_turn=0,
            text="permission child",
        )
        pending = await self.wait(worker, "waiting")
        self.assertNotIn("private-", json.dumps(pending))
        request = pending["permissions"][0]
        self.assertEqual(request["child"], {"title": "Reviewer"})
        self.assertIn("child.txt", request["detail"])
        reply = {
            "id": worker,
            "permission": request["id"],
            "option": "yes",
        }
        for fields in ({}, {"child": 1}):
            self.assertEqual(await self.post("reply", 409, **(reply | fields)), "stale")
        await self.post("reply", **reply, child=True)
        rows = [
            m for m in (await self.wait(worker, "idle"))["messages"] if m.get("child")
        ]
        self.assertEqual([m["kind"] for m in rows], ["agent", "tool", "permission"])
        self.assertEqual(rows[0]["text"], "Child analysis")
        self.assertEqual(rows[1]["status"], "completed")
        self.assertEqual(rows[2]["status"], "allow_once")
        report = (await self.wait(lead, "idle"))["messages"][-1]
        self.assertEqual(report["kind"], "report")
        self.assertEqual(report["text"], "Checking review\nReview allowed")
