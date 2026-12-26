"""Route browser file and Git operations to an authenticated ADE host."""

import asyncio

from aiohttp import web

from ade.proxy import forward, write
from ade.selection import current, selected
from browser_session import AUTHORIZED, STREAM
from machines import REGISTRY
from resource_paths import COMMIT, validate_path

UPLOAD_SLOTS = web.AppKey("upload_slots", asyncio.Semaphore)


def check_query(request, action):
    # Reject ambiguous selectors before sending a private query to the host.
    query = request.query
    if action == "git-files":
        required = {"path"}
    elif action in ("git-diff", "git-status") and "head" in query:
        required = {"path", "base", "head"}
        if action == "git-diff":
            required.add("file")
        if request.method != "GET" or not all(
            COMMIT.fullmatch(query.get(k, "")) for k in ("base", "head")
        ):
            raise ValueError
    else:
        return
    if (
        len(query) != len(required)
        or set(query) != required
        or not query["path"].startswith("/")
    ):
        raise ValueError
    validate_path(query["path"])
    if "file" in query:
        rel = query["file"]
        validate_path(rel)
        if not rel or rel.startswith("/") or rel.partition("/")[0] == ".git":
            raise ValueError


async def file_request(request):
    endpoint = selected(request)
    action = request.match_info["action"]
    try:
        check_query(request, action)
    except ValueError:
        raise web.HTTPBadRequest() from None
    return await forward(request, endpoint, action)


async def upload(request):
    endpoint = selected(request)
    slots = request.app[UPLOAD_SLOTS]
    if slots.locked():
        raise web.HTTPTooManyRequests()
    ws = web.WebSocketResponse(max_msg_size=262145, compress=False)
    registry = request.app[REGISTRY]
    host = request.match_info["host"]
    clients = registry.clients.setdefault(host, set())
    clients.add(ws)
    request[STREAM] = ws

    def authorized():
        return (
            not ws.closed
            and request[AUTHORIZED]()
            and registry.clients.get(host) is clients
            and current(request, endpoint)
        )

    try:
        async with slots:
            await ws.prepare(request)
            if authorized():
                await write(ws, endpoint, authorized)
    finally:
        clients.discard(ws)
        if ws.prepared:
            await ws.close()
    return ws


def register(app):
    app[UPLOAD_SLOTS] = asyncio.Semaphore(4)
    prefix = "/api/{host}/files/"
    app.router.add_get(prefix + "write", upload, allow_head=False)
    app.router.add_get(
        prefix
        + "{action:tree|preview|download|git-files|git-status|git-diff|task-repo}",
        file_request,
        allow_head=False,
    )
    app.router.add_post(prefix + "{action:save|rename|delete|git-diff}", file_request)
