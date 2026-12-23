"""OpenCode's ACP v1 projected child sessions share the root sessionId."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from ade.acp import Replay
from ade.acp_history import History
from ade.agents import Agents, Rejected


def child(session):
    return {
        "opencode/child-session": {
            "id": session,
            "parentID": "private-root",
            "depth": 1,
            "title": "Reviewer",
        }
    }


class ChildTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_root_text_reaches_report_and_child_approval_is_explicit(self):
        cwd = self.enterContext(tempfile.TemporaryDirectory())
        fake = [sys.executable, "-I", str(Path(__file__).with_name("fake_acp.py"))]
        store = Agents({"Test": fake})
        self.addAsyncCleanup(store.shutdown, None)
        store.socket = Path(cwd) / "unused"

        async def wait(agent, state):
            async with asyncio.timeout(5):
                while agent.state != state:
                    self.assertNotEqual(agent.state, "failed", agent.error)
                    await store.changed.wait()

        create = {"action": "create", "profile": "Test", "cwd": cwd}
        lead, worker = store.act(create), store.act(create)
        await wait(lead, "idle")
        await wait(worker, "idle")
        store.act(
            {
                "action": "request_report",
                "id": lead.id,
                "turn": 0,
                "target": worker.id,
                "target_turn": 0,
                "text": "permission child",
            }
        )
        await wait(worker, "waiting")
        pending = worker.detail()
        self.assertNotIn("private-", json.dumps(pending))
        request = pending["permissions"][0]
        self.assertEqual(request["child"], {"title": "Reviewer"})
        self.assertIn("child.txt", request["detail"])
        reply = {
            "action": "reply",
            "id": worker.id,
            "permission": request["id"],
            "option": "yes",
        }
        for fields in ({}, {"child": 1}):
            with self.assertRaises(Rejected) as error:
                store.act(reply | fields)
            self.assertEqual(error.exception.code, "stale")
        store.act(reply | {"child": True})
        await wait(worker, "idle")
        rows = [m for m in worker.detail()["messages"] if m.get("child")]
        self.assertEqual([m["kind"] for m in rows], ["agent", "tool", "permission"])
        self.assertEqual(rows[0]["text"], "Child analysis")
        self.assertEqual(rows[1]["status"], "completed")
        self.assertEqual(rows[2]["status"], "allow_once")
        report = lead.detail()["messages"][-1]
        self.assertEqual(report["kind"], "report")
        self.assertEqual(report["text"], "Checking review\nReview allowed")

    def test_permissions_never_reuse_another_owners_proposal(self):
        history = History()
        history.tool({"toolCallId": "x", "title": "Root", "rawInput": {"path": "root"}})
        for meta in (child("other"), {"opencode/child-session": None}):
            card = history.permission(
                {
                    "toolCall": {"toolCallId": "x", "_meta": meta},
                    "options": [
                        {"kind": "allow_once", "optionId": "y", "name": "Yes"},
                        {"kind": "reject_once", "optionId": "n", "name": "No"},
                    ],
                }
            )
            self.assertIn("child", card)
            self.assertEqual(card["detail"], "")
            self.assertEqual([o["id"] for o in card["options"]], ["n"])

    def test_replay_separates_same_named_children_without_splitting_parent_tool(self):
        client = Mock()
        replay = Replay(client)

        def say(text, meta=None, role="agent"):
            replay.update(
                {
                    "sessionUpdate": role + "_message_chunk",
                    "content": {"type": "text", "text": text},
                    "_meta": meta,
                }
            )

        a, b = child("private-a"), child("private-b")
        tool = {"sessionUpdate": "tool_call", "toolCallId": "x", "title": "Root"}
        replay.update(tool)
        say("A", a, "user")
        say("B", a, "user")
        say("C", a)
        say("D", b)
        say("E", {"opencode/child-session": {}})
        say("F")
        replay.update(dict(tool, title="Child", _meta=a, rawInput="private-input"))
        replay.request_permission(7, {"toolCall": dict(tool, _meta=a)})
        client.permission.assert_called_once_with(7, None)
        replay.update(dict(tool, sessionUpdate="tool_call_update", status="completed"))
        replay.history.finish_turn("interrupted")
        rows = list(replay.history.messages)
        self.assertNotIn("private-", json.dumps(rows))
        self.assertEqual(
            [m["text"] for m in rows], ["Root", "AB", "C", "D", "F", "Child"]
        )
        self.assertEqual(rows[0]["status"], "completed")
        self.assertNotIn("child", rows[4])
        self.assertEqual(rows[-1]["status"], "interrupted")
        self.assertEqual(rows[-1]["child"], {"title": "Reviewer"})
