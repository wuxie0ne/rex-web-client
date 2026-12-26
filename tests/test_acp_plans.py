"""ACP plans are bounded status displays, never an instruction or report."""

import json

from tests.test_acp import AgentFixture


class PlanTests(AgentFixture):
    async def test_live_progress_only_while_the_root_turn_is_active(self):
        agent = await self.create()
        self.assertNotIn("plans", (await self.wait(agent, "idle")))
        await self.post("prompt", id=agent, turn=0, text="permission plan")
        detail = await self.wait(agent, "waiting")
        summary = (await self.state())["agents"][0]
        self.assertEqual((summary["plan_done"], summary["plan_total"]), (1, 2))
        self.assertNotIn("Review code", json.dumps(summary))
        self.assertNotIn("private-", json.dumps(detail))
        root, child = detail["plans"]
        self.assertTrue(root["active"])
        self.assertEqual(child["child"], {"title": "Reviewer"})
        self.assertEqual(child["content"], "## Notes\n<img src=x> Review cases")
        await self.post(
            "reply", id=agent, permission=detail["permissions"][0]["id"], option="yes"
        )
        detail = await self.wait(agent, "idle", 1)
        self.assertNotIn("plan_total", detail)
        (last,) = detail["plans"]
        self.assertFalse(last["active"])
        self.assertEqual([e["status"] for e in last["entries"]], ["completed"] * 2)
        self.assertEqual(detail["messages"][-1]["text"], "Allowed")
        await self.post("prompt", id=agent, turn=1, text="clear plan")
        self.assertNotIn("plans", await self.wait(agent, "idle", 2))
