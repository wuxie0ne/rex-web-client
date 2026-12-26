"""Forward only the registered disk routes to the selected execution host."""

import asyncio
from urllib.parse import quote

import aiohttp
from aiohttp import web

from browser_session import AUTHORIZED

from .relay import relay
from .selection import current, recheck

_ERRORS = {400, 403, 404, 409, 412, 413, 422, 429, 507, 503}

# Bound decoded metadata, including compressed directories and diffs.
_MAX_METADATA = 16 << 20
# Include time spent waiting for a slot shared with persistent streams.
_CONNECT_TIMEOUT = 5


async def forward(request, endpoint, action, *, params=None):
    if action not in {
        "tree",
        "preview",
        "download",
        "save",
        "rename",
        "delete",
        "git-files",
        "git-status",
        "git-diff",
        "task-repo",
    }:
        raise web.HTTPNotFound()
    payload = None
    request_headers = {}
    if request.method == "POST":
        payload = await request.clone(client_max_size=1 << 20).read()
        request_headers["Content-Type"] = (
            "application/octet-stream" if action == "git-diff" else "application/json"
        )
    if action == "download":
        request_headers["Accept-Encoding"] = "identity"
    # Commit comparisons must never read live files.
    route = "/v1/files/"
    if action in {"git-status", "git-diff"} and "head" in request.query:
        route += "commits/"
    timeout = aiohttp.ClientTimeout(
        total=None,
        connect=_CONNECT_TIMEOUT,
        sock_read=130 if action == "delete" else 35,
    )

    response = None
    try:
        recheck(request, endpoint)
        async with (
            endpoint.connection() as client,
            client.request(
                request.method,
                route + action,
                params=request.query if params is None else params,
                data=payload,
                allow_redirects=False,
                timeout=timeout,
                headers=request_headers,
            ) as upstream,
        ):
            recheck(request, endpoint)
            if upstream.status != 200:
                if upstream.status == 501 and route == "/v1/files/commits/":
                    raise web.HTTPNotImplemented()
                if upstream.status not in _ERRORS:
                    raise web.HTTPBadGateway()
                headers = {}
                if (state := upstream.headers.get("X-Delete-State")) in (
                    "partial",
                    "unstarted",
                ):
                    headers["X-Delete-State"] = state
                return web.Response(status=upstream.status, headers=headers)
            if action != "download":
                if upstream.content_type != "application/json":
                    raise web.HTTPBadGateway()
                body = bytearray()
                async for chunk in upstream.content.iter_chunked(65536):
                    recheck(request, endpoint)
                    if len(body) + len(chunk) > _MAX_METADATA:
                        raise web.HTTPBadGateway()
                    body.extend(chunk)
                # Reading a large directory or diff can outlive this login.
                recheck(request, endpoint)
                return web.Response(body=body, content_type="application/json")
            # A reverse proxy may still compress the response. aiohttp
            # decodes it, but Content-Length counts the encoded bytes.
            encoding = upstream.headers.get("Content-Encoding", "identity").lower()
            if upstream.content_type != "application/octet-stream" or encoding not in (
                "identity",
                "gzip",
                "deflate",
                "zstd",
            ):
                raise web.HTTPBadGateway()
            name = request.query.get("path", "").rsplit("/", 1)[-1]
            response = web.StreamResponse(
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Disposition": "attachment; filename*=UTF-8''"
                    + quote(name, safe=""),
                    "Cache-Control": "private, no-store",
                    "X-Content-Type-Options": "nosniff",
                }
            )
            if encoding == "identity" and upstream.content_length is not None:
                response.content_length = upstream.content_length
            await response.prepare(request)
            async for chunk in upstream.content.iter_chunked(65536):
                if not request[AUTHORIZED]() or not current(request, endpoint):
                    raise ConnectionError()
                await response.write(chunk)
            return response
    except (OSError, ValueError, aiohttp.ClientError) as exc:
        if response is not None and response.prepared:
            if request.transport:
                request.transport.close()
            return response
        raise web.HTTPBadGateway() from exc


async def write(ws, endpoint, authorized):
    """Forward a bounded window of chunks, keeping commit behind all acks."""
    pending = asyncio.Queue(maxsize=4)

    async def send(upstream):
        while authorized():
            async with asyncio.timeout(35):
                item = await ws.receive()
                if item.type == web.WSMsgType.TEXT:
                    # Includes the explicit commit. Recheck the grant after
                    # the last acknowledgement even if the client sent early.
                    await pending.join()
                elif item.type != web.WSMsgType.BINARY:
                    return
                await pending.put(None)
                if not authorized():
                    return
                if item.type == web.WSMsgType.TEXT:
                    await upstream.send_str(item.data)
                else:
                    await upstream.send_bytes(item.data)

    async def acknowledge(upstream):
        while authorized():
            async with asyncio.timeout(35):
                reply = await upstream.receive_json()
                if not authorized():
                    return
                await ws.send_json(reply)
                if "received" not in reply:
                    return
                pending.get_nowait()
                pending.task_done()

    try:
        async with endpoint.stream("files/write") as upstream:
            await relay(send(upstream), acknowledge(upstream))
    except (aiohttp.ClientError, OSError, ValueError, TypeError, asyncio.QueueEmpty):
        if not ws.closed and authorized():
            await ws.send_json({"error": 502})
