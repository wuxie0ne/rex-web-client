"""The gateway binds session operations to one registered ADE endpoint."""

import unittest
import uuid
from unittest.mock import AsyncMock

from aiohttp import web

from ade import gateway
from ade.endpoint import HostError
from browser_session import AUTHORIZED
from machines import REGISTRY
from session_ops import manage


class Sessions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.endpoint = AsyncMock()
        self.tid = str(uuid.uuid4())
        self.sid = "term:" + self.tid

    async def test_move(self):
        before = str(uuid.uuid4())
        await gateway.change(
            self.endpoint,
            {
                "action": "move",
                "session_id": self.sid,
                "before_session_id": "term:" + before,
            },
        )
        self.endpoint.request.assert_awaited_once_with(
            "terminals", {"action": "move", "id": self.tid, "before": before}
        )

    async def test_create_filters_browser_supplied_arguments(self):
        self.endpoint.request.return_value = {
            "id": self.tid,
            "label": "test",
            "cwd": "/tmp",
        }
        args = {"action": "create", "key": "a" * 16, "cwd": "/tmp"}
        result = await gateway.change(self.endpoint, {**args, "argv": ["ignored"]})
        self.endpoint.request.assert_awaited_once_with("terminals", args)
        self.assertTrue(result["cwd_verified"])
        self.assertEqual(result["session_id"], self.sid)

    async def test_reject_ambiguous_targets(self):
        for sid in ("session:" + self.tid, "term:123", self.tid):
            with self.assertRaises(web.HTTPBadRequest):
                await gateway.change(
                    self.endpoint, {"action": "destroy", "session_id": sid}
                )
        self.endpoint.request.assert_not_called()

    async def test_rename_conflict_and_endpoint_replacement(self):
        registry = AsyncMock(ade={"studio": self.endpoint})
        request = AsyncMock(match_info={"host": "studio"}, app={REGISTRY: registry})
        request.__getitem__.side_effect = {AUTHORIZED: lambda: True}.__getitem__
        body = AsyncMock()
        request.clone = lambda **kwargs: body
        data = {
            "action": "destroy",
            "session_id": self.sid,
            "expected": "A",
            "confirm": "A",
        }
        body.json.return_value = data
        self.endpoint.request.side_effect = HostError(409, "changed_label")
        with self.assertRaises(web.HTTPConflict):
            await manage(request)
        self.endpoint.request.assert_awaited_once_with(
            "terminals",
            {"action": "destroy", "id": self.tid, "expected": "A", "confirm": "A"},
        )

        async def replace():
            registry.ade["studio"] = AsyncMock()
            return data

        body.json.side_effect = replace
        with self.assertRaises(web.HTTPGone):
            await manage(request)
        self.endpoint.request.assert_awaited_once()
        registry.ade["studio"].request.assert_not_awaited()
