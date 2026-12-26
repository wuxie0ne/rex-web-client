"""Translate the browser's existing addresses at the ADE host boundary."""

import asyncio
import re
from itertools import islice

from aiohttp import ClientError, WSServerHandshakeError, web

import files
from machines import REGISTRY

from .endpoint import CredentialsRejected, HostError

ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
APP = re.compile(r"[a-zA-Z0-9_.+-]{1,32}")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
DIRECTION = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def _status(raw):
    # OSC 7501 is terminal output. A permission here is just a status label,
    # never an ACP request. Only send bounded, single-line display fields.
    if not isinstance(raw, dict):
        return None
    state = raw.get("state")
    if state not in ("idle", "working", "blocked", "error", "done"):
        return None
    record = {"state": state}
    app, kind, progress = raw.get("app"), raw.get("kind"), raw.get("progress")
    if isinstance(app, str) and APP.fullmatch(app):
        record["app"] = app
    if state == "blocked" and kind in ("permission", "question", "auth"):
        record["kind"] = kind
    if (
        state in ("working", "blocked")
        and type(progress) is int
        and 0 <= progress <= 100
    ):
        record["progress"] = progress
    for key, limit in (("title", 192), ("msg", 2048)):
        value = raw.get(key)
        if (
            isinstance(value, str)
            and len(value) <= limit
            and not CONTROL.search(value)
            and len(value.encode()) <= limit
        ):
            record[key] = DIRECTION.sub("", value)
    return record


def status_records(row):
    """Validate hc snapshots and the same fields received from an ADE host."""
    # hc 0.1.23 keeps the root in status and only named children in records.
    root = _status(row.get("status"))
    result = {"": root} if root else {}
    children = row.get("records")
    if isinstance(children, dict):
        for key, raw in islice(children.items(), 256 - len(result)):
            if not isinstance(key, str) or len(key) > 128:
                continue
            parts = key.split("/")
            if len(parts) > 8 or not all(APP.fullmatch(part) for part in parts):
                continue
            if record := _status(raw):
                result[key] = record
    return result


def terminal_id(sid, bid=None):
    if (
        not isinstance(sid, str)
        or not sid.startswith("term:")
        or not ID.fullmatch(sid[5:])
    ):
        raise web.HTTPBadRequest()
    if bid is not None and bid != sid[5:]:
        raise web.HTTPBadRequest()
    return sid[5:]


def target(row):
    return {
        "block_id": row["id"],
        "session_id": "term:" + row["id"],
        "label": row["label"],
    }


def _program_records(terminal):
    records = status_records(terminal)
    for key, record in records.items():
        record["id"] = key
        # OSC 7501 inherits the closest app, even across missing parents.
        # Recompute on each snapshot because a parent may arrive later.
        parent = key
        while True:
            if app := records.get(parent, {}).get("app"):
                record["effective_app"] = app
                break
            if not parent:
                break
            parent = parent.rpartition("/")[0]
    return list(records.values())


def snapshot(payload):
    tree, blocks = [], []
    for terminal in payload["terminals"]:
        ref = target(terminal)
        bid = ref["block_id"]
        heading = terminal["title"] or terminal["program"]
        tree.append(
            {
                "session_id": ref["session_id"],
                "label": ref["label"],
                "items": [
                    {
                        "window_id": bid,
                        "block_id": bid,
                        "window": ref["label"],
                        "label": heading,
                    }
                ],
            }
        )
        blocks.append(
            {
                "block_id": bid,
                "session_id": ref["session_id"],
                "session": ref["label"],
                "window": ref["label"],
                "block": heading,
                "program": terminal["program"],
                "cwd": terminal["cwd"],
                "records": _program_records(terminal),
                "exit_code": terminal["exit_code"],
                "live": terminal["live"],
            }
        )
    return {
        "tree": tree,
        "blocks": blocks,
        "version": payload["version"],
        "revision": 1,
        "signals": {},
        "capabilities": ["format", "list_dir"],
    }


async def describe(endpoint, sid, bid):
    tid = terminal_id(sid, bid)
    data = await endpoint.request("terminals")
    for row in data["terminals"]:
        if row["id"] == tid:
            return row
    raise web.HTTPNotFound()


async def capture(endpoint, tid):
    data = await endpoint.request(f"terminals/{tid}/snapshot")
    if data.get("scope") not in ("screen", "history"):
        raise web.HTTPBadGateway()
    return data


async def change(endpoint, data, *, argv=None):
    if not isinstance(data, dict):
        raise web.HTTPBadRequest()
    action = data.get("action")
    if action == "create":
        body = {k: data[k] for k in ("action", "key", "cwd", "label") if k in data}
        if argv is not None:
            body["argv"] = argv
        result = await endpoint.request("terminals", body)
        ref = target(result)
        if "cwd" in body:
            ref["cwd_verified"] = result["cwd"] == body["cwd"]
        return ref
    sid = data.get("session_id")
    body = {"action": action, "id": terminal_id(sid)}
    if action == "move" and "before_session_id" in data:
        before = data["before_session_id"]
        body["before"] = terminal_id(before) if before is not None else None
    elif action in ("rename", "destroy"):
        body.update({k: data[k] for k in ("expected", "confirm", "label") if k in data})
    else:
        raise web.HTTPBadRequest()
    await endpoint.request("terminals", body)
    return {"session_id": sid}


async def bridge(ws, endpoint, sid, bid):
    tid = terminal_id(sid, bid)

    async def browser_to_host(upstream):
        async for frame in ws:
            if frame.type == web.WSMsgType.BINARY:
                await upstream.send_bytes(frame.data)
            elif frame.type == web.WSMsgType.TEXT:
                await upstream.send_str(frame.data)

    async def host_to_browser(upstream):
        async for frame in upstream:
            if frame.type == web.WSMsgType.BINARY:
                await ws.send_bytes(frame.data)
            elif frame.type == web.WSMsgType.TEXT:
                await ws.send_str(frame.data)
        if upstream.close_code == 1008:
            await ws.close(code=1008)

    try:
        path = f"terminals/{tid}/stream?local_input={tid}"
        async with endpoint.stream(path, compress=True) as upstream:
            jobs = [
                asyncio.create_task(fn(upstream))
                for fn in (browser_to_host, host_to_browser)
            ]
            try:
                done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                for job in done:
                    job.result()
            finally:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
    except WSServerHandshakeError as exc:
        if exc.status not in (404, 410):
            raise
        # A reverse proxy can return 404/410 for the stream alone. Ask the
        # host about the original ID before changing a pane's lifecycle.
        try:
            row = await describe(endpoint, sid, bid)
        except web.HTTPNotFound:
            await ws.send_json({"type": "exit", "missing": True})
            return
        if not row["live"]:
            history = await capture(endpoint, tid)
            await ws.send_json(
                {"type": "resize", "cols": row["cols"], "rows": row["rows"]}
            )
            # Render a finished check as literal text. Do not process escape
            # sequences a second time when replaying a text-only capture.
            text = "".join(c for c in history["text"] if c in "\n\t" or c.isprintable())
            await ws.send_bytes(b"V" + text.replace("\n", "\r\n").encode())
            await ws.send_json({"type": "exit", "code": row["exit_code"]})


async def discover_agents(request, endpoint, body):
    # Only the temporary history lookup belongs to this connection. Prompts,
    # restores and decisions must keep their host-side delivery semantics.
    query = asyncio.create_task(endpoint.request("agents", body))
    try:
        while not query.done():
            await asyncio.wait([query], timeout=0.25)
            if not request.transport or request.transport.is_closing():
                raise web.HTTPGone()
        return query.result()
    finally:
        query.cancel()
        await asyncio.gather(query, return_exceptions=True)


async def agents(request):
    registry = request.app[REGISTRY]
    host = request.match_info["host"]
    endpoint = registry.ade.get(host)
    if not endpoint:
        raise web.HTTPNotFound()
    try:
        if request.method == "POST":
            body = await request.clone(client_max_size=128 << 10).json()
            if not isinstance(body, dict):
                raise web.HTTPBadRequest()
            if not request[files.AUTHORIZED]():
                raise web.HTTPUnauthorized()
            if registry.ade.get(host) is not endpoint:
                raise web.HTTPGone()
            if body.get("action") == "discover":
                result = await discover_agents(request, endpoint, body)
            elif body.get("action") in ("summarize_checked", "lookup_summary"):
                from task_checks import CHECKS

                # The browser names an immutable run. Only the gateway supplies
                # facts about that run, including the host-observed exit code.
                if body.keys() != {
                    "action",
                    "key",
                    "id",
                    "reports",
                    "turn",
                    "check",
                    "note",
                }:
                    raise web.HTTPBadRequest()
                try:
                    body["check"] = request.app[CHECKS].evidence(
                        host, body["id"], body["check"]
                    )
                except web.HTTPConflict:
                    return web.json_response({"error": "stale"}, status=409)
                result = await endpoint.request("review-summary", body)
            else:
                result = await endpoint.request("agents", body)
        else:
            query = {
                k: request.query[k]
                for k in ("id", "since", "detail_since", "tail")
                if k in request.query
            }
            result = await endpoint.request("agents", **query)
    except CredentialsRejected:
        return web.json_response(
            {"error": "unavailable"}, status=502, headers={"X-ADE-Error": "credentials"}
        )
    except HostError as exc:
        if exc.status in (400, 404, 409, 429, 422, 413, 503):
            return web.json_response({"error": exc.error}, status=exc.status)
        raise web.HTTPBadGateway()
    except (ValueError, RecursionError):
        raise web.HTTPBadRequest()
    except (OSError, ClientError):
        raise web.HTTPBadGateway()
    if not request[files.AUTHORIZED]():
        raise web.HTTPUnauthorized()
    if registry.ade.get(host) is not endpoint:
        raise web.HTTPGone()
    return web.json_response(result)
