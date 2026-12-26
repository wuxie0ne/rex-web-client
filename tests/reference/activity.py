"""One shared ADE event feed per watched host, never a PTY client."""

import asyncio
import json

from aiohttp import web

from ade.endpoint import CredentialsRejected
from browser_session import STREAM
from machines import REGISTRY

WATCHERS = web.AppKey("watchers", dict)


class Watch:
    def __init__(self):
        self.close_code = 1000
        self.listeners = set()
        self.latest = None

    def publish(self, message):
        self.latest = message
        for queue in self.listeners:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(message)

    async def run(self, endpoint, snapshot):
        try:
            async with endpoint.stream("terminals/events", compress=True) as feed:
                async for event in feed:
                    if event.type != web.WSMsgType.TEXT:
                        break
                    state = await snapshot(event.json())
                    self.publish(json.dumps(state, ensure_ascii=False))
            return
        except web.HTTPGone:
            self.close_code = 4004
        except CredentialsRejected:
            self.close_code = CredentialsRejected.close_code
        finally:
            self.publish(None)


async def shutdown(app):
    sockets = [ws for group in app[REGISTRY].clients.values() for ws in group]
    await asyncio.gather(
        *(ws.close(code=1001) for ws in sockets), return_exceptions=True
    )


async def subscribe(request, h, endpoint, snapshot, errors):
    registry = request.app[REGISTRY]
    watches = request.app[WATCHERS]
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=256, compress=True)
    request[STREAM] = ws
    await ws.prepare(request)
    if registry.ade.get(h) is not endpoint:
        await ws.close(code=4004)
        return ws
    clients = registry.clients.setdefault(h, set())
    clients.add(ws)
    watch = watches.get(h)
    if not watch or watch.task.done() or watch.clients is not clients:
        watch = watches[h] = Watch()
        watch.clients = clients
        watch.task = asyncio.create_task(watch.run(endpoint, snapshot))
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
