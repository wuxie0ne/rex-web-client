"""One read-only Rex control connection per watched host, never a PTY client."""

import asyncio
import json
import re

from aiohttp import web

import files
from machines import REGISTRY
from rexapi import TERM, Rex

WATCHERS = web.AppKey("watchers", dict)
STRUCTURE = {
    "session_created",
    "session_destroyed",
    "session_moved",
    "session_label_changed",
    "session_view_changed",
    "window_created",
    "window_closed",
    "window_label_changed",
    "block_created",
    "block_closed",
    "event_dropped",
}
ACTIVITY = {
    "title_changed",
    "process_changed",
    "pwd_changed",
    "program_status_changed",
    "program_status_removed",
    "child_exited",
}


def stable_title(value):
    # A spinning braille prefix can change many times per second in Codex.
    return re.sub(r"^[\u2800-\u28ff]\s*", "", (value or "").strip())[:256]


class Watch:
    def __init__(self):
        self.listeners = set()
        self.latest = None
        self.changed = asyncio.Event()
        self.full = True
        self.dirty = set()
        self.titles = {}

    def invalidate(self, event):
        if event.get("type") == "session_event":
            event = event["payload"]["event"]
        kind = event.get("type")
        if kind in STRUCTURE:
            self.full = True
            self.titles.clear()
        elif kind == "block_event":
            data = event.get("payload", {})
            if (
                data.get("creator_name", TERM) != TERM
                or data.get("name") not in ACTIVITY
            ):
                return
            bid = data.get("block_id")
            if bid and data["name"] == "title_changed":
                info = data.get("payload") or {}
                key = (info.get("owner"), stable_title(info.get("title")))
                if self.titles.get(bid) == key:
                    return
                self.titles[bid] = key
            if len(self.dirty) < 1024 and bid:
                self.dirty.add(data["block_id"])
            else:
                self.full = True
        else:
            return
        self.changed.set()

    def publish(self, message):
        self.latest = message
        for queue in self.listeners:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(message)

    async def run(self, registry, h, snapshot):
        try:
            async with Rex(await registry.path(h)) as r:
                r.on_event = self.invalidate
                version = await r.call("server.version")
                state = None
                while True:
                    # Clear before querying. Any event during a read triggers another pass.
                    self.changed.clear()
                    dirty = None if self.full else self.dirty
                    self.full, self.dirty = False, set()
                    async with asyncio.timeout(20):
                        state = await snapshot(r, version, state, dirty)
                    message = json.dumps(state, ensure_ascii=False)
                    if self.latest != message:
                        self.publish(message)
                    if not self.changed.is_set():
                        signal = asyncio.create_task(self.changed.wait())
                        try:
                            done, _ = await asyncio.wait(
                                [signal, r.reader],
                                timeout=45,
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            if r.reader in done:
                                raise ConnectionError("watch ended")
                            if not done:
                                self.full = True
                                continue
                        finally:
                            signal.cancel()
                    await asyncio.sleep(0.18)
        finally:
            self.publish(None)


async def shutdown(app):
    sockets = [ws for group in app[REGISTRY].clients.values() for ws in group]
    await asyncio.gather(
        *(ws.close(code=1001) for ws in sockets), return_exceptions=True
    )


async def subscribe(request, h, snapshot, errors):
    registry = request.app[REGISTRY]
    watches = request.app[WATCHERS]
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=256, compress=False)
    request[files.STREAM] = ws
    await ws.prepare(request)
    if not registry.available(h):
        await ws.close(code=4004)
        return ws
    clients = registry.clients.setdefault(h, set())
    clients.add(ws)
    watch = watches.get(h)
    if not watch or watch.task.done() or watch.clients is not clients:
        watch = watches[h] = Watch()
        watch.clients = clients
        watch.task = asyncio.create_task(watch.run(registry, h, snapshot))
    queue = asyncio.Queue(1)
    watch.listeners.add(queue)
    if watch.latest is not None:
        queue.put_nowait(watch.latest)

    async def send():
        try:
            while (message := await queue.get()) is not None:
                async with asyncio.timeout(10):
                    await ws.send_str(message)
        finally:
            await ws.close()

    sender = asyncio.create_task(send())
    try:
        async for _ in ws:
            await ws.close(code=1008)
    finally:
        clients.discard(ws)
        watch.listeners.discard(queue)
        sender.cancel()
        if not watch.listeners:
            if watches.get(h) is watch:
                del watches[h]
            if not watch.task.done():
                watch.task.cancel()
            try:
                await watch.task
            except (asyncio.CancelledError, *errors):
                pass
        await asyncio.gather(sender, return_exceptions=True)
    return ws
