"""Read-only tools bound to one ADE terminal."""

import asyncio
import posixpath

from aiohttp import ClientError, web

import files
from ade import gateway

SLOTS = asyncio.Semaphore(4)


async def handle(request):
    endpoint = files.remote(request)
    if endpoint is None:
        raise web.HTTPNotFound()
    sid = request.query.get("session_id", "")
    bid = request.query.get("block_id", "")
    action = request.match_info["action"]
    tid = gateway.terminal_id(sid, bid)
    if SLOTS.locked():
        raise web.HTTPTooManyRequests()
    try:
        async with SLOTS:
            if action == "info":
                await gateway.describe(endpoint, sid, bid)
                return web.json_response({})
            if action == "capture" and request.query.get("format", "text") == "text":
                data = await gateway.capture(endpoint, tid)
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
                from ade.proxy import forward

                terminal = await gateway.describe(endpoint, sid, bid)
                path = request.query.get("path", "")
                try:
                    files.validate(path)
                except ValueError:
                    raise web.HTTPBadRequest() from None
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
