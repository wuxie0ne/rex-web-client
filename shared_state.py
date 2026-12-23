"""Atomic service documents with revision-only notifications to other browsers."""

import asyncio
import json
import os
from tempfile import NamedTemporaryFile

from aiohttp import web

import files


def supports_commit_ranges(request):
    # Older clients discard the second commit and display a working diff.
    return request.headers.get("X-ADE-Layout") == "commit-ranges"


class SharedState:
    def __init__(self, path, default):
        self.path = path
        self.clients = set()
        self.snapshot = json.loads(path.read_text()) if path.exists() else default

    async def replace(self, snapshot):
        # No await before replacement. Callers compare revisions in the same
        # event loop turn, even when a different browser initiated the write.
        revision = snapshot["revision"]
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=self.path.parent, mode="w", delete_on_close=False
        ) as f:
            json.dump(snapshot, f)
            f.close()
            os.replace(f.name, self.path)
        self.snapshot = snapshot
        await asyncio.gather(
            *(ws.send_json(revision) for ws in self.clients), return_exceptions=True
        )

    async def events(self, request):
        ws = web.WebSocketResponse(heartbeat=30)
        request[files.STREAM] = ws
        await ws.prepare(request)
        self.clients.add(ws)
        try:
            await ws.send_json(self.snapshot["revision"])
            async for _ in ws:
                break
        finally:
            self.clients.discard(ws)
        return ws

    async def shutdown(self, app):
        await asyncio.gather(*(ws.close() for ws in self.clients))
