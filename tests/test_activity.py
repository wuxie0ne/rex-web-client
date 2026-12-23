import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import activity
import server


class Activity(unittest.IsolatedAsyncioTestCase):
    def test_coalesce_and_ignore_private_events(self):
        watch = activity.Watch()
        watch.full = False

        def block(name):
            watch.invalidate(
                {
                    "type": "session_event",
                    "payload": {
                        "event": {
                            "type": "block_event",
                            "payload": {"name": name, "block_id": "x"},
                        }
                    },
                }
            )

        block("clipboard_written")
        watch.invalidate({"type": "client_joined"})
        self.assertFalse(watch.changed.is_set())
        for name in [
            "program_status_removed",
            "program_status_changed",
            "pwd_changed",
            "process_changed",
        ]:
            block(name)
            self.assertTrue(watch.changed.is_set())
            watch.changed.clear()
        self.assertEqual(watch.dirty, {"x"})
        self.assertFalse(watch.full)
        watch.signal("block", "progress_report", {"state": "set", "progress": 50})
        watch.invalidate({"type": "event_dropped"})
        self.assertFalse(watch.signals)
        self.assertTrue(watch.full)
        q = asyncio.Queue(1)
        watch.listeners.add(q)
        watch.publish("old")
        watch.publish("fresh")
        self.assertEqual(q.get_nowait(), "fresh")

    def test_ignore_title_animation(self):
        watch = activity.Watch()
        for title, changed in [
            ("⠋ Task", True),
            ("⠙ Task", False),
            ("New task", True),
            ("", True),
        ]:
            watch.changed.clear()
            watch.invalidate(
                {
                    "type": "block_event",
                    "payload": {
                        "block_id": "a",
                        "name": "title_changed",
                        "payload": {"title": title},
                    },
                }
            )
            self.assertEqual(watch.changed.is_set(), changed)

    async def test_dirty_pane_only(self):
        tree = [
            {
                "label": "test",
                "session_id": "s",
                "items": [
                    {"window": "w", "block_id": bid, "label": "shell"}
                    for bid in ("a", "b")
                ],
            }
        ]
        previous = {"tree": tree, "blocks": [{"block_id": "a"}, {"block_id": "b"}]}
        r = AsyncMock()
        r.call.side_effect = [
            {"records": [{"state": "working", "private": "secret"}]},
            {},
        ]
        result = await server.snapshot(
            r, {"api_revision": 31, "rex_version": "1"}, previous, {"b"}
        )
        self.assertEqual(
            [c.kwargs["block_id"] for c in r.call.await_args_list], ["b", "b"]
        )
        self.assertIs(result["blocks"][0], previous["blocks"][0])
        self.assertEqual(result["blocks"][1]["records"], [{"state": "working"}])

    async def test_event_during_read(self):
        watch = activity.Watch()
        calls = []
        ready = asyncio.Event()
        registry = SimpleNamespace(path=AsyncMock(return_value="fake"), ade={})

        async def read(r, version, previous, dirty):
            calls.append(dirty)
            if len(calls) == 1:
                watch.invalidate({"type": "session_created"})
            else:
                ready.set()
            return {}

        with patch("activity.Rex") as factory:
            r = factory.return_value.__aenter__.return_value
            r.reader = asyncio.get_running_loop().create_future()
            task = asyncio.create_task(watch.run(registry, "local", read))
            await asyncio.wait_for(ready.wait(), 2)
            r.reader.set_result(None)
            with self.assertRaises(ConnectionError):
                await asyncio.wait_for(task, 2)
            self.assertEqual(calls, [None, None])
