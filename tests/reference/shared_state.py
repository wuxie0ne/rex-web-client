"""Atomic service documents with revision-only notifications to other browsers."""

import asyncio
import json

from aiohttp import web

from browser_session import STREAM
from state_file import write_json


def supports_commit_ranges(request):
    # Older clients discard the second commit and display a working diff.
    return request.headers.get("X-ADE-Layout") == "commit-ranges"


class SharedState:
    def __init__(self, path, default):
        self.path = path
        self.clients = {}
        self.snapshot = json.loads(path.read_text()) if path.exists() else default

    def replace(self, snapshot):
        # Compare and replace in one event loop turn. Revision messages only
        # invalidate a browser's copy. A newer revision supersedes a queued one.
        revision = snapshot["revision"]
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(self.path, snapshot)
        self.snapshot = snapshot
        for queue in self.clients.values():
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(revision)

    @staticmethod
    async def send(ws, queue):
        try:
            while True:
                revision = await queue.get()
                async with asyncio.timeout(10):
                    await ws.send_json(revision)
        except (TimeoutError, ConnectionError):
            await ws.close()

    async def events(self, request):
        ws = web.WebSocketResponse(heartbeat=30)
        request[STREAM] = ws
        await ws.prepare(request)
        queue = self.clients[ws] = asyncio.Queue(1)
        queue.put_nowait(self.snapshot["revision"])
        sender = asyncio.create_task(self.send(ws, queue))
        try:
            async for _ in ws:
                break
        finally:
            del self.clients[ws]
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        return ws

    async def shutdown(self, app):
        await asyncio.gather(*(ws.close() for ws in self.clients))
