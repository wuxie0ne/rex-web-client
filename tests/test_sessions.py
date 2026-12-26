"""Browser operations against a disposable gateway, execution host and PTY."""

import unittest
import uuid

from tests.ade_fixture import host_at, studio_config
from tests.hc_fixture import isolated_hc
from tests.web_client import signed_in_client

SESSIONS = "/api/studio/sessions"


class Sessions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        core = await self.enterAsyncContext(isolated_hc())
        self.cwd = core.parent / "project"
        self.cwd.mkdir()
        socket = await self.enterAsyncContext(host_at(core.parent / "host", core, {}))
        self.client, self.headers = await signed_in_client(
            self, core.parent / "web", studio_config(socket)
        )

    async def change(self, action, status=200, **fields):
        result = await self.client.post(
            SESSIONS, headers=self.headers, json={"action": action, **fields}
        )
        self.assertEqual(result.status, status)
        return result

    async def create(self, label):
        # An empty argv would be rejected by the host if forwarded.
        reply = await self.change(
            "create", label=label, key=uuid.uuid4().hex, cwd=str(self.cwd), argv=[]
        )
        row = await reply.json()
        self.assertTrue(row["cwd_verified"])
        self.assertEqual(row["session_id"], "term:" + row["block_id"])
        return row

    async def order(self):
        reply = await self.client.get(SESSIONS, headers=self.headers)
        self.assertEqual(reply.status, 200)
        return [row["session_id"] for row in await reply.json()]

    async def test_move(self):
        a = (await self.create("A"))["session_id"]
        b = (await self.create("B"))["session_id"]
        await self.change("move", session_id=b, before_session_id=a)
        self.assertEqual(await self.order(), [b, a])
        await self.change("move", session_id=b, before_session_id=None)
        self.assertEqual(await self.order(), [a, b])

    async def test_reject_ambiguous_and_stale_targets(self):
        row = await self.create("A")
        tid, sid = row["block_id"], row["session_id"]
        for target in ("session:" + tid, "term:123", tid):
            await self.change(
                "destroy", 400, session_id=target, expected="A", confirm="A"
            )
        await self.change("rename", session_id=sid, expected="A", label="B")
        conflict = await self.change(
            "destroy", 409, session_id=sid, expected="A", confirm="A"
        )
        self.assertEqual(await conflict.text(), "portico.session_changed")
        self.assertEqual(await self.order(), [sid])
        await self.change("destroy", session_id=sid, expected="B", confirm="B")
        self.assertFalse(await self.order())

    async def test_terminal_tree_uses_selected_cwd_and_filter(self):
        row = await self.create("Build")
        (self.cwd / "hello world").touch()
        (self.cwd / "other").touch()
        params = {
            "session_id": row["session_id"],
            "block_id": row["block_id"],
            "path": "",
            "prefix": "HELLO",
        }
        url = "/api/studio/terminal/tree"
        for override in ({"path": "../outside"}, {"block_id": str(uuid.uuid4())}):
            invalid = await self.client.get(
                url, params=params | override, headers=self.headers
            )
            self.assertEqual(invalid.status, 400)
        response = await self.client.get(url, params=params, headers=self.headers)
        self.assertEqual(response.status, 200)
        result = await response.json()
        self.assertEqual(result["path"], str(self.cwd))
        self.assertEqual([item["name"] for item in result["items"]], ["hello world"])
        self.assertFalse(result["truncated"])
