"""Translate the browser's existing addresses at the ADE host boundary."""

import re
from itertools import islice

from aiohttp import WSServerHandshakeError, web

from .relay import relay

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


def _tree_entry(ref, heading):
    bid = ref["block_id"]
    return {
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


def tree(payload):
    """The sidebar needs labels, never terminal program records."""
    return [
        _tree_entry(target(row), row["title"] or row["program"])
        for row in payload["terminals"]
    ]


def snapshot(payload, *, include_tree=True):
    entries, blocks = [], []
    for terminal in payload["terminals"]:
        ref = target(terminal)
        heading = terminal["title"] or terminal["program"]
        if include_tree:
            entries.append(_tree_entry(ref, heading))
        blocks.append(
            {
                "block_id": ref["block_id"],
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
        **({"tree": entries} if include_tree else {}),
        "blocks": blocks,
        "version": payload["version"],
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
            await relay(browser_to_host(upstream), host_to_browser(upstream))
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
