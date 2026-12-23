"""Small, typed subset of the official Rex session API."""

import asyncio
import re

from aiohttp import ClientError, web

import files
from ade import gateway
from ade.endpoint import HostError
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


async def change(r, data, *, argv=None):
    if not isinstance(data, dict):
        raise web.HTTPBadRequest()
    action = data.get("action")
    if action == "create":
        key = data.get("key")
        if not isinstance(key, str) or not KEY.fullmatch(key):
            raise web.HTTPBadRequest()
        label = name(data["label"]) if "label" in data else None
        block = {"flavor": TERM + ".shell"}
        if "cwd" in data:
            cwd = data["cwd"]
            if (
                not isinstance(cwd, str)
                or not cwd.startswith("/")
                or "\0" in cwd
                or len(cwd.encode()) > 4095
            ):
                raise web.HTTPBadRequest(text="无法获取当前目录")
            block["options"] = {"cwd": cwd}
        if argv:
            # Only the task launcher supplies user-selected argv. Rex may
            # fall back to HOME, so require a successful cd before exec. The
            # directory is an argument, never part of the script or PTY input.
            block["options"]["command"] = [
                "/bin/sh",
                "-c",
                'CDPATH= cd "$1" || exit 1; shift; exec "$@"',
                "rex-ade",
                cwd,
                *argv,
            ]
        res = await r.call(
            "session.create",
            **({"label": label} if label else {}),
            idempotency_key="rex-web-" + key,
            initial_windows=[{"layout": {"block": block}}],
        )
        ref = {
            "session_id": res["session_id"],
            "block_id": res["initial_windows"][0]["block_ids"][0],
        }
        if label is None or "cwd" in data:
            # session.create doesn't include the server-assigned label.
            joined = await r.call("session.attach", session_id=res["session_id"])
            label = label or joined["view"]["label"]
        result = {**ref, "label": label}
        if "cwd" in data:
            # Rex can silently start in $HOME if the directory disappeared.
            # Creation has succeeded, so a failed check must not invite retry.
            try:
                process = await r.call(TERM + ".process", **ref, args={})
                actual = (process.get("child") or {}).get("cwd")
            except (RuntimeError, OSError, ClientError):
                actual = None
            result["cwd_verified"] = actual == data["cwd"]
        return result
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
    endpoint = registry.ade.get(h)
    try:
        # An absolute cwd may fill PATH_MAX before JSON escaping.
        data = await request.clone(client_max_size=32768).json()
    except ValueError:
        raise web.HTTPBadRequest()
    if not request[files.AUTHORIZED]():
        raise web.HTTPUnauthorized()
    # A paired host can be disabled and re-enabled while the body arrives.
    # Even the same address and host ID then belong to a new connection.
    if registry.ade.get(h) is not endpoint:
        raise web.HTTPGone(text="配置已更新，请刷新后重试")
    try:
        if endpoint:
            return web.json_response(await gateway.change(endpoint, data))
        async with asyncio.timeout(25), Rex(await registry.path(h)) as r:
            return web.json_response(await change(r, data))
    except HostError as exc:
        if exc.status == 404:
            raise web.HTTPNotFound(text="会话已不存在，请刷新列表")
        if exc.status == 400:
            raise web.HTTPBadRequest(text="请检查终端名称和目录")
        if exc.error == "changed_label":
            raise web.HTTPConflict(text="会话名称已变化，请刷新后再操作")
        raise web.HTTPConflict(text="结果未确认，请先刷新会话列表")
    except RuntimeError:
        raise web.HTTPConflict(text="Rex 未接受操作，请核对会话名称及状态")
    except (OSError, KeyError, ValueError, IndexError, ClientError):
        raise web.HTTPBadGateway(text="结果未确认，请先刷新会话列表")


async def close_with_undo(request):
    """A single undo lease holds the Rex client that performed the close."""
    registry = request.app[REGISTRY]
    h = request.match_info["host"]
    if not registry.available(h) or h in registry.ade:
        raise web.HTTPNotFound()
    ws = web.WebSocketResponse(heartbeat=15, max_msg_size=2048, compress=False)
    request[files.STREAM] = ws
    await ws.prepare(request)
    clients = registry.clients.setdefault(h, set())
    clients.add(ws)
    closed = False
    try:
        async with asyncio.timeout(15):
            packet = await ws.receive()
            if packet.type != web.WSMsgType.TEXT:
                return ws
            data = packet.json()
            sid = data.get("session_id") if isinstance(data, dict) else None
            if (
                not isinstance(sid, str)
                or not SID.fullmatch(sid)
                or not data.get("expected")
            ):
                await ws.close(code=1008)
                return ws
        async with Rex(await registry.path(h)) as r:
            async with asyncio.timeout(20):
                view = (await r.call("session.attach", session_id=sid))["view"]
                if not view.get("windows") or view["label"] != data["expected"]:
                    await ws.send_json({"error": "会话名称已变化，请刷新后再操作"})
                    return ws
                if (
                    not request[files.AUTHORIZED]()
                    or ws.closed
                    or not registry.available(h)
                ):
                    return ws
                await r.call("session.destroy", session_id=sid, undoable=True)
                closed = True
                await ws.send_json({"type": "closed"})
            # Losing control identity also loses undo. No automatic retry.
            try:
                async with asyncio.timeout(50):
                    packet = await ws.receive()
            except TimeoutError:
                return ws
            if (
                packet.type == web.WSMsgType.TEXT
                and packet.data == "undo"
                and request[files.AUTHORIZED]()
                and registry.available(h)
            ):
                restored = await r.call("client.undo_close")
                if restored.get("session_id") != sid:
                    raise ValueError
                await ws.send_json({"type": "restored"})
    except (OSError, ClientError, RuntimeError, KeyError, TypeError, ValueError):
        if not ws.closed:
            await ws.send_json(
                {
                    "error": "无法恢复，请刷新会话列表"
                    if closed
                    else "结果未确认，请先刷新会话列表"
                }
            )
    finally:
        clients.discard(ws)
        await ws.close()
    return ws
