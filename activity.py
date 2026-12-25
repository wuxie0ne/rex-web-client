"""One read-only Rex control connection per watched host, never a PTY client."""

import asyncio
import json
import re
import time

from aiohttp import web

import files
from ade.endpoint import CredentialsRejected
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
SIGNALS = {
    "progress_report",
    "bell",
    "desktop_notification",
    "ports_changed",
    "program_resume_changed",
}
OPTIONAL = {
    "list_dir",
    "download_begin",
    "format",
    "blob_read",
    "set_theme",
    "ports",
    "program_resume_records",
}


async def terminal_capabilities(r):
    try:
        data = await r.call("block_creator.list")
    except RuntimeError:
        return None
    if isinstance(data, dict):
        for creator in data.get("creators") or []:
            if creator.get("name") == TERM:
                methods = (creator.get("api") or {}).get("methods")
                if isinstance(methods, dict):
                    return sorted(OPTIONAL.intersection(methods))
    return None


def stable_title(value):
    # A spinning braille prefix can change many times per second in Codex.
    return re.sub(r"^[\u2800-\u28ff]\s*", "", (value or "").strip())[:256]


class Watch:
    def __init__(self):
        self.close_code = 1000
        self.listeners = set()
        self.latest = None
        self.changed = asyncio.Event()
        self.full = True
        self.dirty = set()
        self.titles = {}
        self.signals = {}

    def signal(self, bid, kind, info):
        if not bid:
            return
        # Bell and desktop events can contain private terminal text. Only
        # relay a change stamp. The UI does not need a copy of the event.
        note = self.signals.setdefault(bid, {})
        if kind == "progress_report":
            state = info.get("state")
            if state in ("set", "pause", "error", "indeterminate"):
                bar = {"state": state}
                value = info.get("progress")
                if type(value) is int and 0 <= value <= 100:
                    bar["progress"] = value
                note["progress"] = bar
            else:
                note.pop("progress", None)
        elif kind == "ports_changed":
            note["ports"] = sum(
                row.get("protocol") == "tcp" for row in info.get("ports") or []
            )
            note["details"] = time.monotonic_ns() // 1000000
        elif kind == "program_resume_changed":
            note["details"] = time.monotonic_ns() // 1000000
        else:
            note[kind] = time.monotonic_ns() // 1000000
        self.changed.set()

    def invalidate(self, event):
        if event.get("type") == "session_event":
            event = event["payload"]["event"]
        kind = event.get("type")
        if kind in STRUCTURE:
            self.full = True
            self.titles.clear()
            if kind == "event_dropped":
                self.signals.clear()
        elif kind == "block_event":
            data = event.get("payload", {})
            if data.get("creator_name", TERM) != TERM:
                return
            bid = data.get("block_id")
            name = data.get("name")
            if name in SIGNALS:
                self.signal(bid, name, data.get("payload") or {})
                return
            if name not in ACTIVITY:
                return
            if name == "child_exited":
                self.signals.pop(bid, None)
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
            if endpoint := registry.ade.get(h):
                async with endpoint.stream("terminals/events", compress=True) as feed:
                    async for event in feed:
                        if event.type != web.WSMsgType.TEXT:
                            break
                        state = await snapshot(event.json())
                        self.publish(json.dumps(state, ensure_ascii=False))
                return
            async with Rex(await registry.path(h)) as r:
                r.on_event = self.invalidate
                version, capabilities = await asyncio.gather(
                    r.call("server.version"), terminal_capabilities(r)
                )
                state = None
                while True:
                    # Clear before querying. Any event during a read triggers another pass.
                    self.changed.clear()
                    dirty = None if self.full else self.dirty
                    self.full, self.dirty = False, set()
                    async with asyncio.timeout(20):
                        state = await snapshot(r, version, state, dirty)
                    # A signal-only update reuses the existing pane data.
                    if dirty is None:
                        live = {item["block_id"] for item in state.get("blocks", [])}
                        for bid in set(self.signals) - live:
                            self.signals.pop(bid, None)
                    message = json.dumps(
                        {
                            **state,
                            "signals": self.signals,
                            "capabilities": capabilities,
                        },
                        ensure_ascii=False,
                    )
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
        except CredentialsRejected:
            self.close_code = CredentialsRejected.close_code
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
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=256, compress=True)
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
            await ws.close(code=watch.close_code)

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
