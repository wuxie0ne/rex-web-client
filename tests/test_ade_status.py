"""OSC 7501 status across the independent host and the browser gateway."""

import asyncio
import sys
import unittest
import uuid

from tests.ade_fixture import host_at, studio_config
from tests.hc_client import HcClient
from tests.hc_fixture import isolated_hc
from tests.host_client import HostClient
from tests.web_client import signed_in_client

# Emit only status. A title or prompt change could wake the observer even if
# a change to a child record alone failed to propagate.
PROGRAM = r"""
import os, sys, tty
tty.setraw(0)
for report in sys.argv[1:]:
    os.write(1, f"\x1b]7501;{report}\x1b\\".encode())
    os.read(0, 1)
"""


async def watch_steps(client, headers, writer, count):
    steps = []
    async with (
        client.ws_connect("/api/studio/events", headers=headers) as events,
        asyncio.timeout(6),
    ):
        previous = []
        while len(steps) < count:
            (block,) = (await events.receive_json())["blocks"]
            records = block["records"]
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
        socket = await self.enterAsyncContext(isolated_hc())
        hc = await self.enterAsyncContext(HcClient(socket))
        sock = await self.enterAsyncContext(
            host_at(socket.parent / "server", socket, profiles={})
        )
        host = HostClient(sock)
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
            client, headers = await signed_in_client(
                self, socket.parent / "web", studio_config(sock)
            )
            steps = await watch_steps(client, headers, writer, len(reports))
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
