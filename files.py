"""Route browser file and Git operations to an authenticated ADE host."""

import asyncio
import re

from aiohttp import web

COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
AUTHORIZED = web.RequestKey("authorized")
STREAM = web.RequestKey("stream", web.WebSocketResponse)
slots = asyncio.Semaphore(4)
ERRORS = {400, 403, 404, 409, 412, 422, 507, 503}


def validate(path):
    """Check browser paths and task references without accessing gateway disk."""
    if (
        not isinstance(path, str)
        or "\0" in path
        or "\\" in path
        or len(path.encode()) > 4095
    ):
        raise ValueError
    relative = path.removeprefix("/")
    if relative and any(part in ("", ".", "..") for part in relative.split("/")):
        raise ValueError


def remote(request):
    from machines import REGISTRY

    return request.app[REGISTRY].ade.get(request.match_info["host"])


def require_authorized(request):
    if not request[AUTHORIZED]():
        raise web.HTTPUnauthorized()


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
    validate(query["path"])
    if "file" in query:
        rel = query["file"]
        validate(rel)
        if not rel or rel.startswith("/") or rel.partition("/")[0] == ".git":
            raise ValueError


async def file_request(request):
    from ade.proxy import forward

    endpoint = remote(request)
    if endpoint is None:
        raise web.HTTPNotFound()
    action = request.match_info["action"]
    try:
        check_query(request, action)
    except ValueError:
        raise web.HTTPBadRequest() from None
    return await forward(request, endpoint, action)


async def upload(request):
    from ade.proxy import write
    from machines import REGISTRY

    endpoint = remote(request)
    if endpoint is None:
        raise web.HTTPNotFound()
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
            and remote(request) is endpoint
        )

    try:
        async with slots:
            await ws.prepare(request)
            await write(ws, endpoint, authorized)
    finally:
        clients.discard(ws)
        if ws.prepared:
            await ws.close()
    return ws


def register(app):
    prefix = "/api/{host}/files/"
    app.router.add_get(prefix + "write", upload, allow_head=False)
    app.router.add_get(
        prefix
        + "{action:tree|preview|download|git-files|git-status|git-diff|task-repo}",
        file_request,
        allow_head=False,
    )
    app.router.add_post(prefix + "{action:save|rename|delete|git-diff}", file_request)
