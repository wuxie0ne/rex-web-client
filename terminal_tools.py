"""Read-only tools bound to a single Rex terminal."""

import asyncio
import io
import ipaddress
import json
import uuid
from urllib.parse import quote

from aiohttp import ClientError, WSMsgType, web

import file_worker
import native_files
from ade import gateway
from machines import REGISTRY
from rexapi import TERM, Rex, TerminalGone, attach

CHUNK = 256 << 10
LIMIT = 32 << 20
SLOTS = asyncio.Semaphore(4)


async def read_blob(r, ref, blob, initial=b"", limit=LIMIT):
    # Rex offsets count unescaped UTF-8 bytes. Zero is an alias for whichever
    # blob is newest, so never use it to continue a particular capture.
    if type(blob) is not int or blob <= 0:
        raise ValueError("invalid blob id")
    data = bytearray(initial)
    while True:
        part = await r.call(
            TERM + ".blob_read",
            **ref,
            args={"id": blob, "offset": len(data), "max_bytes": CHUNK},
        )
        if part["id"] != blob:
            raise ValueError("blob changed")
        data.extend(part["data"].encode())
        if max(len(data), part["total"]) > limit:
            raise web.HTTPRequestEntityTooLarge(
                max_size=limit, actual_size=part["total"]
            )
        if part["eof"]:
            if len(data) != part["total"]:
                raise ValueError("incomplete blob")
            return bytes(data)
        if not part["data"]:
            raise ValueError("empty chunk")


async def capture(r, ref, fmt):
    if fmt not in ("text", "html", "vt"):
        raise web.HTTPBadRequest()
    data = await r.call(
        TERM + ".format",
        **ref,
        args={"format": fmt, "max_bytes": CHUNK, "trim": True, "unwrap": True},
    )
    result = data["content"].encode()
    if "id" in data:
        result = await read_blob(r, ref, data["id"], result)
    elif data.get("eof") is False or data.get("truncated"):
        raise ValueError("incomplete capture")
    if fmt == "html":
        # Keep exported output self-contained when opened from disk.
        result = (
            b'<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
            b"content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
            b"<title>Rex</title>" + result
        )
    return result


def safe_ports(data):
    processes = {p["pid"]: p for p in data.get("processes") or []}
    rows = []
    for row in data.get("ports") or []:
        if row.get("protocol") != "tcp":
            continue
        host, port = row.get("address"), row.get("port")
        if not isinstance(host, str):
            continue
        try:
            ipaddress.ip_address(host)
        except ValueError:
            continue
        if type(port) is not int or not 0 < port < 65536:
            continue
        process = processes.get(row.get("pid"), {})
        name = process.get("script") or process.get("name") or ""
        rows.append(
            {
                "port": port,
                "address": host,
                "name": name.rsplit("/", 1)[-1],
                "cwd": process.get("cwd", ""),
            }
        )
    return {
        "ports": rows,
        "partial": data.get("status") == "partial" or bool(data.get("truncated")),
    }


async def list_ports(r, ref):
    data = await r.call(TERM + ".ports", **ref, args={})
    if data.get("truncated") and data.get("id"):
        data = json.loads(await read_blob(r, ref, data["id"], limit=4 << 20))
    return safe_ports(data)


async def inspect_terminal(r, ref):
    try:
        info = await list_ports(r, ref)
    except RuntimeError:
        info = {}
    try:
        state = await r.call(TERM + ".program_resume_records", **ref, args={})
        # Commands and environment variables can contain credentials.
        info["resumable"] = any(
            rec.get("chosen") is True for rec in state.get("records") or []
        )
    except RuntimeError:
        pass
    return info


def validated_path(value):
    try:
        file_worker.validate(value)
    except ValueError:
        raise web.HTTPBadRequest()
    if value and value != "~" and not value.startswith(("/", "~/")):
        raise web.HTTPBadRequest()
    if value.startswith("/") and value[1:].partition("/")[0] in ("proc", "sys", "dev"):
        raise web.HTTPForbidden()
    return value


async def directory(r, ref, path, prefix=""):
    data = await r.call(
        TERM + ".list_dir",
        **ref,
        args={
            "path": validated_path(path),
            "files": True,
            "limit": 20000,
            "prefix": prefix,
        },
    )
    if data["status"] == "not_dir":
        return {"kind": "file", "path": data["path"]}
    if data["status"] == "missing":
        raise web.HTTPNotFound()
    if data["status"] != "ok":
        raise web.HTTPForbidden()
    items = []
    for entry in data["entries"] or []:
        name = entry["name"]
        if name in ("", ".", "..") or "/" in name or "\0" in name:
            continue
        kind = "file" if entry.get("file") else "dir"
        items.append({"name": name, "kind": kind, "link": bool(entry.get("symlink"))})
    items.sort(key=lambda item: (item["kind"] != "dir", item["name"].casefold()))
    return {
        "path": data["path"],
        "home": data.get("home"),
        "items": items,
        "truncated": data["truncated"],
    }


async def read_file(request, r, ref, path, preview):
    if not path or path in ("/", "~"):
        raise web.HTTPBadRequest()
    meta = await r.call(
        TERM + ".download_begin",
        **ref,
        args={"ref": "download:" + str(uuid.uuid4()), "path": validated_path(path)},
    )
    async with native_files.channel(r, meta) as ws:
        if preview:
            head = bytearray()
            while True:
                msg = await ws.receive()
                if msg.type == WSMsgType.CLOSE and msg.data == 1000:
                    break
                if msg.type != WSMsgType.BINARY:
                    raise ConnectionError("incomplete preview")
                head.extend(msg.data[: file_worker.LIMIT + 1 - len(head)])
                if len(head) > file_worker.LIMIT:
                    break
            return web.json_response(
                {"size": meta["size"], **file_worker.preview_data(bytes(head))}
            )
        if request.query.get("image") == "1":
            # A file can grow after the preview and even after download_begin.
            image = io.BytesIO()
            await native_files.finish(ws, image, 12 << 20)
            return web.Response(
                body=image.getvalue(), content_type="application/octet-stream"
            )
        response = web.StreamResponse(
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(meta["name"], safe=""),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            }
        )
        # Size is advisory. Do not set Content-Length from an earlier stat.
        await response.prepare(request)
        try:
            while True:
                msg = await ws.receive()
                if msg.type == WSMsgType.CLOSE and msg.data == 1000:
                    return response
                if msg.type != WSMsgType.BINARY:
                    raise ConnectionError("incomplete download")
                if msg.data:
                    await response.write(msg.data)
        except (OSError, ClientError, RuntimeError, asyncio.CancelledError):
            # An HTTP error after prepare would make a truncated file look
            # complete. End the transport without a final chunk instead.
            if request.transport:
                request.transport.close()
            raise


async def handle(request):
    h = request.match_info["host"]
    registry = request.app[REGISTRY]
    if not registry.available(h):
        raise web.HTTPNotFound()
    sid = request.query.get("session_id", "")
    bid = request.query.get("block_id", "")
    if endpoint := registry.ade.get(h):
        action = request.match_info["action"]
        tid = gateway.terminal_id(sid, bid)
        if SLOTS.locked():
            raise web.HTTPTooManyRequests()
        try:
            async with SLOTS:
                if action == "info":
                    await gateway.describe(endpoint, sid, bid)
                    return web.json_response({})
                if (
                    action == "capture"
                    and request.query.get("format", "text") == "text"
                ):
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

                    await gateway.describe(endpoint, sid, bid)
                    return await forward(request, endpoint, action)
                raise web.HTTPBadRequest()
        except (OSError, ClientError, RuntimeError, ValueError, KeyError):
            raise web.HTTPBadGateway()
    if not sid.startswith("session:") or not bid.startswith("block:"):
        raise web.HTTPBadRequest()
    op = request.match_info["action"]
    if SLOTS.locked():
        raise web.HTTPTooManyRequests()
    try:
        async with (
            SLOTS,
            asyncio.timeout(120 if op == "download" else 30),
            Rex(await registry.path(h)) as r,
        ):
            ref = await attach(r, sid, bid)
            if op == "capture":
                fmt = request.query.get("format", "text")
                result = await capture(r, ref, fmt)
                suffix = "txt" if fmt == "text" else fmt
                return web.Response(
                    body=result,
                    content_type="application/octet-stream",
                    headers={
                        "Content-Disposition": f'attachment; filename="terminal.{suffix}"',
                        "X-Content-Type-Options": "nosniff",
                    },
                )
            if op == "info":
                return web.json_response(await inspect_terminal(r, ref))
            path = request.query.get("path", "")
            if op == "tree":
                return web.json_response(
                    await directory(r, ref, path, request.query.get("prefix", ""))
                )
            return await read_file(request, r, ref, path, op == "preview")
    except TerminalGone:
        raise web.HTTPNotFound()
    except RuntimeError as e:
        raise {
            "not_found": web.HTTPNotFound,
            "permission_denied": web.HTTPForbidden,
            "forbidden": web.HTTPForbidden,
            "method_not_found": web.HTTPNotImplemented,
        }.get(str(e), web.HTTPBadGateway)()
    except (OSError, ValueError, KeyError, TypeError, ClientError):
        raise web.HTTPBadGateway()
