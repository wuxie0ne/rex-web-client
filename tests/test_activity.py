"""Only the latest terminal snapshot is needed by a slow browser."""

import asyncio
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

from activity import Watch
from ade.endpoint import CredentialsRejected


class Activity(unittest.IsolatedAsyncioTestCase):
    def test_coalesce_per_listener(self):
        watch = Watch()
        fast, slow = asyncio.Queue(1), asyncio.Queue(1)
        watch.listeners.update([fast, slow])
        watch.publish("first")
        self.assertEqual(fast.get_nowait(), "first")
        watch.publish("second")
        for q in (fast, slow):
            self.assertEqual(q.get_nowait(), "second")
        self.assertEqual(watch.latest, "second")

    async def test_credentials_stop_the_feed(self):
        watch = Watch()

        @asynccontextmanager
        async def stream(path, compress):
            self.assertEqual(path, "terminals/events")
            raise CredentialsRejected
            yield

        endpoint = SimpleNamespace(stream=stream)
        await watch.run(
            SimpleNamespace(ade={"studio": endpoint}), "studio", AsyncMock()
        )
        self.assertEqual(watch.close_code, 4403)
        self.assertIsNone(watch.latest)
