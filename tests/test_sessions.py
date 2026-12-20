import unittest
from unittest.mock import AsyncMock

from aiohttp import web

from session_ops import change

SID = "session:00000000-1111-2222-3333-000000000001"


class Sessions(unittest.IsolatedAsyncioTestCase):
    async def test_work_context(self):
        from server import work_context

        r = AsyncMock()
        r.call.return_value = {
            "home": "/home/demo",
            "child": {"name": "fish", "cwd": "/home/demo"},
            "foreground": {"name": "pi", "cwd": "/home/demo/src/demo", "pid": 42},
        }
        self.assertEqual(
            await work_context(r, {}), {"cwd": "~/src/demo", "program": "pi"}
        )
        self.assertEqual(
            (await work_context(r, {}, abbreviate=False))["cwd"], "/home/demo/src/demo"
        )
        r.call.return_value["foreground"] = None
        self.assertEqual(await work_context(r, {}), {"cwd": "~", "program": "fish"})
        r.call.return_value["child"]["cwd"] = "/home/demo2"
        self.assertEqual((await work_context(r, {}))["cwd"], "/home/demo2")
        r.call.side_effect = RuntimeError("unsupported")
        self.assertEqual(await work_context(r, {}), {})

    async def test_create_fixed_shell(self):
        r = AsyncMock()
        r.call.return_value = {
            "session_id": SID,
            "initial_windows": [{"block_ids": ["b"]}],
        }
        result = await change(
            r,
            {
                "action": "create",
                "key": "x" * 16,
                "label": " demo ",
                "command": "ignore",
            },
        )
        self.assertEqual(result["block_id"], "b")
        r.call.assert_awaited_once_with(
            "session.create",
            label="demo",
            idempotency_key="rex-web-" + "x" * 16,
            initial_windows=[
                {"layout": {"block": {"flavor": "com.superlogical.terminal.shell"}}}
            ],
        )

    async def test_create_without_label(self):
        r = AsyncMock()
        r.call.side_effect = [
            {"session_id": SID, "initial_windows": [{"block_ids": ["b"]}]},
            {"view": {"label": "dawn-marsh"}},
        ]
        item = await change(r, {"action": "create", "key": "x" * 16})
        self.assertEqual(
            item, {"session_id": SID, "label": "dawn-marsh", "block_id": "b"}
        )
        self.assertNotIn("label", r.call.await_args_list[0].kwargs)
        r.call.assert_awaited_with("session.attach", session_id=SID)

    async def test_destroy_guard(self):
        for expected, confirm in [
            ("old", "old"),
            ("demo", "wrong"),
            ("demo", None),
            ("demo", "demo"),
        ]:
            r = AsyncMock()
            r.call.return_value = {"sessions": [{"session_id": SID, "label": "demo"}]}
            req = {
                "action": "destroy",
                "session_id": SID,
                "expected": expected,
                "confirm": confirm,
            }
            if expected == confirm == "demo":
                await change(r, req)
                r.call.assert_awaited_with("session.destroy", session_id=SID)
            else:
                with self.assertRaises((web.HTTPBadRequest, web.HTTPConflict)):
                    await change(r, req)
                self.assertEqual(r.call.await_count, 2)

    async def test_reject_partial_id(self):
        r = AsyncMock()
        with self.assertRaises(web.HTTPBadRequest):
            await change(r, {"action": "destroy", "session_id": "session:123456"})
        r.call.assert_not_called()

    async def test_listing_during_removal(self):
        from server import session_views

        live = {"session_id": SID}
        gone = {"session_id": "gone"}
        r = AsyncMock()
        r.call.side_effect = [
            {"sessions": [gone, live]},
            RuntimeError("gone"),
            {"sessions": [live]},
            {"windows": []},
        ]
        self.assertEqual([s async for s in session_views(r)], [(live, {"windows": []})])
        r.call.side_effect = [
            {"sessions": [live]},
            RuntimeError("broken"),
            {"sessions": [live]},
        ]
        with self.assertRaisesRegex(RuntimeError, "broken"):
            await anext(session_views(r))
