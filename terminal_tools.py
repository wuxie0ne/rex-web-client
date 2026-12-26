"""Read-only tools bound to one ADE terminal."""

import asyncio
import posixpath

from aiohttp import ClientError, web

from ade import gateway
from ade.proxy import forward
from ade.selection import recheck, selected
from resource_paths import validate_path

SLOTS = web.AppKey("terminal_tool_slots", asyncio.Semaphore)


async def handle(request):
    endpoint = selected(request)
    sid = request.query.get("session_id", "")
    bid = request.query.get("block_id", "")
    action = request.match_info["action"]
    tid = gateway.terminal_id(sid, bid)
    slots = request.app[SLOTS]
    if slots.locked():
        raise web.HTTPTooManyRequests()
    try:
        async with slots:
            if action == "capture" and request.query.get("format", "text") == "text":
                data = await gateway.capture(endpoint, tid)
                recheck(request, endpoint)
                return web.Response(
                    body=data["text"].encode(),
                    content_type="application/octet-stream",
                    headers={
                        "Content-Disposition": 'attachment; filename="terminal.txt"',
                        "X-Content-Type-Options": "nosniff",
                        "X-Capture-Complete": "1" if data["complete"] else "0",
                        "X-Capture-Scope": data["scope"],
                    },
                )
            if action in ("tree", "preview", "download"):
                path = request.query.get("path", "")
                try:
                    validate_path(path)
                except ValueError:
                    raise web.HTTPBadRequest() from None
                terminal = await gateway.describe(endpoint, sid, bid)
                if path != "~" and not path.startswith(("/", "~/")):
                    cwd = terminal.get("cwd")
                    if not cwd or not posixpath.isabs(cwd):
                        raise web.HTTPNotFound()
                    path = posixpath.join(cwd, path) if path else cwd
                params = {"path": path}
                if action == "tree":
                    params["prefix"] = request.query.get("prefix", "")
                return await forward(request, endpoint, action, params=params)
            raise web.HTTPBadRequest()
    except (OSError, ClientError, RuntimeError, ValueError, KeyError):
        raise web.HTTPBadGateway()


def register(app):
    app[SLOTS] = asyncio.Semaphore(4)
    app.router.add_get(
        "/api/{host}/terminal/{action:tree|preview|download|capture}",
        handle,
        allow_head=False,
    )
