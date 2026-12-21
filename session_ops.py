"""Small, typed subset of the official Rex session API."""

import asyncio
import re

from aiohttp import ClientError, web

from machines import REGISTRY
from rexapi import TERM, Rex

SID = re.compile(r"session:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
KEY = re.compile(r"[a-zA-Z0-9-]{16,80}")


def name(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 128
    ):
        raise web.HTTPBadRequest(text="请输入 1 至 128 个可见字符")
    return value.strip()


async def change(r, data):
    if not isinstance(data, dict):
        raise web.HTTPBadRequest()
    action = data.get("action")
    if action == "create":
        key = data.get("key")
        if not isinstance(key, str) or not KEY.fullmatch(key):
            raise web.HTTPBadRequest()
        label = name(data["label"]) if "label" in data else None
        res = await r.call(
            "session.create",
            **({"label": label} if label else {}),
            idempotency_key="rex-web-" + key,
            initial_windows=[{"layout": {"block": {"flavor": TERM + ".shell"}}}],
        )
        if label is None:
            # session.create doesn't include the server-assigned label.
            joined = await r.call("session.attach", session_id=res["session_id"])
            label = joined["view"]["label"]
        return {
            "session_id": res["session_id"],
            "block_id": res["initial_windows"][0]["block_ids"][0],
            "label": label,
        }
    sid = data.get("session_id")
    if (
        action not in ("rename", "destroy", "move")
        or not isinstance(sid, str)
        or not SID.fullmatch(sid)
    ):
        raise web.HTTPBadRequest()
    if action == "move":
        before = data.get("before_session_id")
        if "before_session_id" not in data or (
            before is not None
            and (
                not isinstance(before, str)
                or not SID.fullmatch(before)
                or before == sid
            )
        ):
            raise web.HTTPBadRequest()
        await r.call("session.attach", session_id=sid)
        await r.call("session.move", session_id=sid, before_session_id=before)
        return {"session_id": sid}
    await r.call("session.attach", session_id=sid)
    rows = (await r.call("session.list")).get("sessions", [])
    row = next((item for item in rows if item["session_id"] == sid), None)
    if row is None:
        raise web.HTTPNotFound(text="会话已不存在，请刷新列表")
    if not data.get("expected") or row.get("label") != data["expected"]:
        raise web.HTTPConflict(text="会话名称已变化，请刷新后再操作")
    if action == "rename":
        await r.call("session.set_label", session_id=sid, label=name(data.get("label")))
    elif data.get("confirm") == row["label"]:
        await r.call("session.destroy", session_id=sid)
    else:
        raise web.HTTPBadRequest(text="确认名称不匹配")
    return {"session_id": sid}


async def manage(request):
    h = request.match_info["host"]
    registry = request.app[REGISTRY]
    if not registry.available(h):
        raise web.HTTPNotFound()
    try:
        data = await request.json()
    except ValueError:
        raise web.HTTPBadRequest()
    try:
        async with asyncio.timeout(25), Rex(await registry.path(h)) as r:
            return web.json_response(await change(r, data))
    except RuntimeError:
        raise web.HTTPConflict(text="Rex 未接受操作，请核对会话名称及状态")
    except (OSError, KeyError, ValueError, IndexError, ClientError):
        raise web.HTTPBadGateway(text="结果未确认，请先刷新会话列表")
