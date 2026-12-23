"""ACP plans are bounded status displays, never an instruction or report."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

from ade.acp import Replay
from ade.acp_history import History, child_session
from ade.agents import Agents


def item(content, status="pending"):
    return {"content": content, "status": status, "priority": "low"}


def named(name, *entries):
    return {
        "sessionUpdate": "plan_update",
        "plan": {"planId": name, "type": "items", "entries": list(entries)},
    }


class PlanTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_progress_only_while_the_root_turn_is_active(self):
        cwd = self.enterContext(tempfile.TemporaryDirectory())
        fake = [sys.executable, "-I", str(Path(__file__).with_name("fake_acp.py"))]
        store = Agents({"Test": fake})
        self.addAsyncCleanup(store.shutdown, None)
        store.socket = Path(cwd) / "unused"
        agent = store.act({"action": "create", "profile": "Test", "cwd": cwd})

        async def wait(state):
            async with asyncio.timeout(5):
                while agent.state != state:
                    self.assertNotEqual(agent.state, "failed", agent.error)
                    await store.changed.wait()

        await wait("idle")
        self.assertNotIn("plans", agent.detail())
        agent.prompt("permission plan")
        await wait("waiting")
        summary = agent.summary()
        self.assertEqual((summary["plan_done"], summary["plan_total"]), (1, 2))
        self.assertNotIn("Review code", json.dumps(summary))
        self.assertNotIn("private-", json.dumps(agent.detail()))
        root, child = agent.detail()["plans"]
        self.assertTrue(root["active"])
        self.assertEqual(child["child"], {"title": "Reviewer"})
        self.assertEqual(child["content"], "## Notes\n<img src=x> Review cases")
        agent.reply(agent.detail()["permissions"][0]["id"], "yes")
        await wait("idle")
        self.assertNotIn("plan_total", agent.summary())
        (last,) = agent.detail()["plans"]
        self.assertFalse(last["active"])
        self.assertEqual([e["status"] for e in last["entries"]], ["completed"] * 2)
        self.assertEqual(agent.detail()["messages"][-1]["text"], "Allowed")
        agent.prompt("clear plan")
        await wait("idle")
        self.assertNotIn("plans", agent.detail())

    def test_replay_replaces_one_plan_even_when_type_changes(self):
        replay = Replay(None)
        meta = {"opencode/child-session": {"id": "private-child", "title": "Helper"}}
        replay.update({"sessionUpdate": "plan", "entries": [item("Legacy")]})
        event = named("private-id", item("Old"), item("Removed"))
        replay.update(event)
        replay.update(dict(named("private-id", item("Child")), _meta=meta))
        replay.update(named("private-id", item("New")))
        replay.update({"sessionUpdate": "plan_removed", "planId": "unknown"})
        replay.update({"sessionUpdate": "plan", "entries": []})
        root, child = replay.history.plans.values()
        self.assertEqual(root["entries"], [item("New")])
        self.assertEqual(child["entries"], [item("Child")])
        self.assertFalse(root["active"])
        self.assertEqual(replay.history.progress(), {})
        replay.update(
            {
                "sessionUpdate": "plan_update",
                "plan": {
                    "planId": "private-id",
                    "type": "markdown",
                    "content": "Updated",
                    "path": "/private-not-a-file",
                },
            }
        )
        replay.update(
            {"sessionUpdate": "plan_removed", "planId": "private-id", "_meta": meta}
        )
        self.assertEqual(
            list(replay.history.plans.values()),
            [{"type": "markdown", "content": "Updated", "active": False}],
        )
        self.assertFalse(replay.history.messages)

    def test_limits_and_duplicate_updates_are_scoped(self):
        history = History()
        child = child_session({"_meta": {"opencode/child-session": {"id": "c"}}})
        plan = named("root", item("Read", "completed"), item("Write"))
        self.assertTrue(history.plan(plan, None, active=True))
        self.assertFalse(history.plan(plan, None, active=True))
        for i in range(6):
            history.plan(named(str(i), item("Child")), child, active=True)
        self.assertTrue(history.plans_truncated)
        self.assertEqual(len(history.plans), 5)
        self.assertEqual(history.progress(), {"plan_done": 1, "plan_total": 2})
        history.plan(named("root", *[item("x" * 300)] * 64), None, active=True)
        large = history.plans[None, "root"]
        self.assertEqual(len(large["entries"]), 32)
        self.assertEqual(len(large["entries"][0]["content"]), 256)
        self.assertTrue(large["truncated"])
        self.assertEqual(history.progress(), {})
        history.plan(plan, None, active=True)
        history.plan(named("second", item("Another")), None, active=True)
        self.assertEqual(history.progress(), {"plan_done": 1, "plan_total": 3})
        for i in range(6):
            history.plan(named(str(i), item("Root")), None, active=True)
        self.assertEqual(len(history.plans), 8)
        self.assertEqual(history.progress(), {})
        history.finish_turn()
        history.plan(plan, None, active=True)
        self.assertEqual(history.progress(), {"plan_done": 1, "plan_total": 2})

    def test_markdown_and_incomplete_checklist_have_no_counts(self):
        history = History()
        history.plan(
            {
                "sessionUpdate": "plan_update",
                "plan": {"type": "markdown", "planId": "a", "content": "x" * 9000},
            },
            None,
            active=True,
        )
        (markdown,) = history.plans.values()
        self.assertEqual(len(markdown["content"]), 8192)
        self.assertTrue(markdown["truncated"])
        self.assertEqual(history.progress(), {})
        history.plan(
            named("b", item("One", "completed"), item("Two", "unknown")),
            None,
            active=True,
        )
        self.assertTrue(history.plans[None, "b"]["truncated"])
        self.assertEqual(history.progress(), {})
