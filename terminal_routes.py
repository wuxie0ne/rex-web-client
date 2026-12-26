"""Browser terminal routes, activity snapshots and check reconciliation."""

import json
import logging
from functools import partial

from aiohttp import ClientError, WSMessageTypeError, web

import activity
import session_ops
import task_checks
import terminal_tools
from ade import gateway
from ade.endpoint import CredentialsRejected
from ade.selection import current, recheck, selected
from browser_session import STREAM
from machines import REGISTRY

HOST_ERRORS = (OSError, ClientError, ValueError, TypeError, RuntimeError, KeyError)


async def tree(request):
    h = request.match_info["host"]
    endpoint = selected(request)
    try:
        result = gateway.tree(await endpoint.request("terminals"))
        recheck(request, endpoint)
        resp = web.json_response(result)
        resp.headers["X-Host-Label"] = json.dumps(
            request.app[REGISTRY].rows[h]["label"], ensure_ascii=True
        )
        return resp
    except HOST_ERRORS as exc:
        print(h, "tree", type(exc).__name__, flush=True)
        raise web.HTTPServiceUnavailable()


async def cwd(request):
    endpoint = selected(request)
    try:
        row = await gateway.describe(
            endpoint,
            request.query.get("session_id", ""),
            request.query.get("block_id", ""),
        )
        recheck(request, endpoint)
        return web.json_response({"cwd": row["cwd"]})
    except HOST_ERRORS:
        raise web.HTTPServiceUnavailable()


async def ade_snapshot(
    checks, h, endpoint, payload=None, *, registry, include_tree=True
):
    tracked = checks.tracked(h)
    # A pushed snapshot may have been queued before a check was launched.
    # Only a fresh read started after tracking that check can prove it gone.
    if payload is not None and tracked:
        present = {row["id"] for row in payload["terminals"]}
        if any(run["target"]["block_id"] not in present for run in tracked):
            payload = None
    if payload is None:
        payload = await endpoint.request("terminals")
    if registry.ade.get(h) is not endpoint:
        raise web.HTTPGone()
    data = gateway.snapshot(payload, include_tree=include_tree)
    checks.observe(tracked, data["blocks"], full=True)
    return data


async def events(request):
    h = request.match_info["host"]
    endpoint = selected(request)
    checks = request.app[task_checks.CHECKS]
    read = partial(ade_snapshot, checks, h, endpoint, registry=request.app[REGISTRY])
    return await activity.subscribe(request, h, endpoint, read, HOST_ERRORS)


async def overview(request):
    h = request.match_info["host"]
    endpoint = selected(request)
    label = request.app[REGISTRY].rows[h]["label"]
    try:
        data = await ade_snapshot(
            request.app[task_checks.CHECKS],
            h,
            endpoint,
            registry=request.app[REGISTRY],
            include_tree=False,
        )
        return web.json_response({"label": label, **data})
    except CredentialsRejected:
        return web.json_response({"label": label, "error": "credentials"}, status=502)
    except HOST_ERRORS:
        return web.json_response({"label": label, "error": "unavailable"}, status=503)


def log_stream_error(host, operation, exc):
    # Exception messages and tracebacks can contain PTY input or file paths.
    if isinstance(exc, PermissionError):
        category = "access"
    elif isinstance(exc, (ClientError, OSError)):
        category = "transport"
    elif isinstance(exc, (ValueError, RuntimeError, WSMessageTypeError)):
        category = "protocol"
    else:
        category = "internal"
    logging.getLogger(__name__).log(
        logging.ERROR if category == "internal" else logging.WARNING,
        "%s %s %s %s",
        host,
        operation,
        category,
        type(exc).__name__,
    )


async def terminal(request):
    h = request.match_info["host"]
    endpoint = selected(request)
    sid, bid = request.query.get("session_id", ""), request.query.get("block_id", "")
    gateway.terminal_id(sid, bid)
    ws = web.WebSocketResponse(
        heartbeat=20,
        max_msg_size=(12 << 20) + 1,
        compress=True,
    )
    request[STREAM] = ws
    await ws.prepare(request)
    registry = request.app[REGISTRY]
    if not current(request, endpoint):
        await ws.close(code=4004)
        return ws
    clients = registry.clients.setdefault(h, set())
    clients.add(ws)
    try:
        await gateway.bridge(ws, endpoint, sid, bid)
    except web.HTTPGone:
        await ws.close(code=4004)
    except CredentialsRejected:
        await ws.close(code=CredentialsRejected.close_code)
    except HOST_ERRORS as exc:
        log_stream_error(h, "attach", exc)
    finally:
        clients.discard(ws)
        await ws.close()
    return ws


def register(app):
    app[activity.WATCHERS] = {}
    app.router.add_get("/api/{host}/events", events)
    app.on_shutdown.append(activity.shutdown)
    app.router.add_get("/api/{host}/sessions", tree)
    app.router.add_post("/api/{host}/sessions", session_ops.manage)
    app.router.add_get("/api/{host}/overview", overview)
    app.router.add_get("/api/{host}/cwd", cwd)
    app.router.add_get("/api/{host}/terminal", terminal)
    app.router.add_get(
        "/api/{host}/terminal/{action:tree|preview|download|capture}",
        terminal_tools.handle,
        allow_head=False,
    )
