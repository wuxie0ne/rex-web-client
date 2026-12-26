"""OSC 7501 status across the independent host and the browser gateway."""

import asyncio
import sys
import unittest
import uuid

from ade.endpoint import Endpoint
from ade.gateway import snapshot, tree
from tests.ade_fixture import host_at
from tests.hc_client import HcClient
from tests.hc_fixture import isolated_hc


def browser_records(terminal):
    payload = {"version": "test", "terminals": [terminal]}
    block = snapshot(payload)["blocks"][0]
    return block["records"]


# Emit only status. A title or prompt change could wake the observer even if
# a change to a child record alone failed to propagate.
PROGRAM = r"""
import os, sys, tty
tty.setraw(0)
for report in sys.argv[1:]:
    os.write(1, f"\x1b]7501;{report}\x1b\\".encode())
    os.read(0, 1)
"""


async def watch_steps(host, writer, count):
    steps = []
    async with host.stream("terminals/events") as events, asyncio.timeout(6):
        previous = []
        while len(steps) < count:
            (terminal,) = (await events.receive_json())["terminals"]
            records = browser_records(terminal)
            if records == previous:
                continue
            steps.append({r["id"]: r for r in records})
            assert len(records) == len(steps[-1])
            previous = records
            if len(steps) < count:
                await writer.write(b".")
    return steps


class LiveStatus(unittest.IsolatedAsyncioTestCase):
    async def test_root_and_children_replace_and_clear_independently(self):
        reports = [
            "state=working:app=build:progress=10",
            "state=blocked:kind=permission:id=test/ui:title=VUk=:msg=Q2hlY2s=",
            "state=error:id=test:app=suite",
            "state=working:id=test/ui:progress=80",
            "state=clear:id=test",
            "state=clear",
            "state=blocked:kind=auth:id=deploy",
            "state=clear:id=deploy",
        ]
        async with (
            isolated_hc() as socket,
            HcClient(socket) as hc,
            host_at(socket.parent / "server", socket, profiles={}) as sock,
        ):
            host = Endpoint.from_config({"socket": str(sock)})
            created = await host.request(
                "terminals",
                {
                    "action": "create",
                    "key": uuid.uuid4().hex,
                    "cwd": str(socket.parent),
                    "label": "Build",
                    "argv": [sys.executable, "-I", "-c", PROGRAM, *reports],
                },
            )
            tid = created["id"]
            try:
                (row,) = (await hc.call("terminal.list", all=True))["terminals"]
                writer = await hc.attach(row["address"], 100, 30)
                steps = await watch_steps(host, writer, len(reports))
            finally:
                await host.request(
                    "terminals",
                    {
                        "action": "destroy",
                        "id": tid,
                        "expected": "Build",
                        "confirm": "Build",
                    },
                )
            self.assertFalse((await host.request("terminals"))["terminals"])

        self.assertEqual(steps[0][""]["progress"], 10)
        self.assertEqual(steps[1][""], steps[0][""])
        self.assertEqual(
            steps[1]["test/ui"],
            {
                "id": "test/ui",
                "state": "blocked",
                "kind": "permission",
                "title": "UI",
                "msg": "Check",
                "effective_app": "build",
            },
        )
        self.assertEqual(steps[2]["test"]["state"], "error")
        self.assertEqual(steps[2]["test/ui"]["effective_app"], "suite")
        self.assertEqual(
            steps[3]["test/ui"],
            {
                "id": "test/ui",
                "state": "working",
                "progress": 80,
                "effective_app": "suite",
            },
        )
        self.assertEqual(steps[4], steps[0])
        self.assertFalse(steps[5])
        self.assertEqual(
            steps[6], {"deploy": {"id": "deploy", "state": "blocked", "kind": "auth"}}
        )
        self.assertFalse(steps[7])


class StatusProjection(unittest.TestCase):
    def row(self, **fields):
        return {
            "id": str(uuid.uuid4()),
            "label": "demo",
            "cwd": "/tmp",
            "title": "",
            "program": "demo",
            "live": True,
            "rows": 30,
            "cols": 100,
            "exit_code": None,
            **fields,
        }

    def test_independent_tree_and_overview_match_combined_event(self):
        rows = [self.row(), self.row(title="editor", status={"state": "working"})]
        payload = {"version": "test", "terminals": rows}
        event = snapshot(payload)
        expected_tree = event.pop("tree")
        self.assertEqual(snapshot(payload, include_tree=False), event)
        # The sidebar is independent of status records and runtime fields.
        labels = [
            {key: row[key] for key in ("id", "label", "title", "program")}
            for row in rows
        ]
        self.assertEqual(tree({"terminals": labels}), expected_tree)

    def test_root_status(self):
        root = {"app": "demo", "state": "working", "progress": 0}
        terminal = self.row(status=root, records={})
        self.assertEqual(
            browser_records(terminal), [dict(root, id="", effective_app="demo")]
        )
        terminal["status"] = None
        self.assertEqual(browser_records(terminal), [])

    def test_untrusted_fields_do_not_create_agent_actions_or_markup(self):
        payload = {
            "id": "spoof",
            "state": "blocked",
            "app": "invalid name",
            "effective_app": "fake",
            "kind": "permission",
            "title": "<b>Build</b>\u202e",
            "msg": "secret\x00",
            "progress": True,
            "permissions": [{"id": "approve"}],
            "argv": ["private"],
        }
        children = {
            "valid": payload,
            "bad//key": payload,
            "x" * 33: payload,
            "a/" * 8 + "a": payload,
            "broken": [],
            "other": {"state": "review"},
        }
        terminal = self.row(records=children)
        expected = {"state": "blocked", "kind": "permission", "title": "<b>Build</b>"}
        self.assertEqual(browser_records(terminal), [dict(expected, id="valid")])

    def test_bounds_and_state_specific_fields(self):
        children = {
            str(i): {
                "state": "done",
                "msg": "审" * 683,
                "title": "检" * 65,
                "kind": "permission",
                "progress": 100,
            }
            for i in range(300)
        }
        terminal = self.row(status={"state": "idle"}, records=children)
        self.assertIn({"id": "0", "state": "done"}, browser_records(terminal))
        self.assertEqual(len(browser_records(terminal)), 256)
