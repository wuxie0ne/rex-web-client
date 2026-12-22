"""Authenticated file operations using the selected machine’s system account."""

import asyncio
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

from aiohttp import WSMsgType, web

import native_files
from file_worker import validate
from machines import REGISTRY
from rexapi import HttpsEndpoint

LOCAL = (sys.executable, "-IBS", str(Path(__file__).with_name("file_worker.py")))


def command(request):
    registry = request.app[REGISTRY]
    h = request.match_info["host"]
    if not registry.available(h):
        raise web.HTTPNotFound()
    if h != registry.local:
        raise web.HTTPForbidden()
    return LOCAL


AUTHORIZED = web.RequestKey("authorized")
STREAM = web.RequestKey("stream", web.WebSocketResponse)
slots = asyncio.Semaphore(4)
ERRORS = {
    400: web.HTTPBadRequest,
    403: web.HTTPForbidden,
    404: web.HTTPNotFound,
    409: web.HTTPConflict,
    412: web.HTTPPreconditionFailed,
    422: web.HTTPUnprocessableEntity,
    507: web.HTTPInsufficientStorage,
    503: web.HTTPServiceUnavailable,
}


async def file_request(request):
    action = request.match_info["action"]
    path = request.query.get("path", "")
    try:
        validate(path)
    except ValueError:
        raise web.HTTPBadRequest()
    cmd = command(request)
    header = {"action": action, "path": path}
    if action in ("rename", "delete"):
        try:
            body = await request.json()
            expected = body["identity"]
            if (
                path in ("", "/")
                or not path.startswith("/")
                or not isinstance(expected, str)
                or not expected
            ):
                raise ValueError
            header["expected"] = expected
            if action == "rename":
                name = body["name"]
                validate(name)
                if (
                    not name.isprintable()
                    or not name
                    or "/" in name
                    or len(name.encode()) > 255
                ):
                    raise ValueError
                header["name"] = name
            # A tab from a previous release only confirmed a move to trash.
            elif body.get("confirm") != path or body.get("permanent") is not True:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise web.HTTPBadRequest()
    if action == "save":
        try:
            body = await request.clone(client_max_size=1024 * 1024).json()
            base, text = body["base"], body["text"]
            if (
                not path
                or not isinstance(base, str)
                or len(base) != 64
                or not isinstance(text, str)
                or len(text.encode()) > 131072
                or "\0" in text
            ):
                raise ValueError
            header.update(base=base, text=text)
        except (KeyError, TypeError, ValueError):
            raise web.HTTPBadRequest()
    if slots.locked():
        raise web.HTTPTooManyRequests()
    async with slots:
        response = None
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=65536 if action == "download" else 16 << 20,
        )
        try:
            async with asyncio.timeout(120 if action == "delete" else 15):
                proc.stdin.write(json.dumps(header).encode())
                await proc.stdin.drain()
                proc.stdin.close()
                meta = json.loads(await proc.stdout.readline())
            if "error" in meta:
                if meta["error"] == 413:
                    raise web.HTTPRequestEntityTooLarge(
                        max_size=20000, actual_size=20001
                    )
                error = ERRORS[meta["error"]]()
                if action == "delete":
                    error.headers["X-Delete-State"] = (
                        "partial" if meta.get("partial") else "unstarted"
                    )
                raise error
            if action != "download":
                return web.json_response(meta)
            response = web.StreamResponse(
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Disposition": "attachment; filename*=UTF-8''"
                    + quote(path.split("/")[-1], safe=""),
                    "Content-Length": str(meta["size"]),
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "private, no-store",
                }
            )
            await response.prepare(request)
            remaining = meta["size"]
            while remaining:
                async with asyncio.timeout(30):
                    part = await proc.stdout.read(min(remaining, 65536))
                    if not part:
                        raise ConnectionError("truncated download")
                    await response.write(part)
                remaining -= len(part)
            return response
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if response is not None and response.prepared:
                if request.transport:
                    request.transport.close()
                return response
            raise web.HTTPBadGateway() from exc
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.communicate()


def target(request):
    if request.path.endswith("/native/write"):
        return native_endpoint(request)
    return command(request)


def native_endpoint(request):
    registry = request.app[REGISTRY]
    h = request.match_info["host"]
    if not registry.available(h) or "url" not in registry.rows[h]:
        raise web.HTTPForbidden()
    return registry.https[registry.rows[h]["url"]]


async def native_download(request):
    endpoint = native_endpoint(request)
    if slots.locked():
        raise web.HTTPTooManyRequests()
    async with slots:
        return await native_files.download(
            request, endpoint, request.query.get("path", "")
        )


async def upload(request):
    cmd = target(request)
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
            and registry.available(host)
            and target(request) == cmd
        )

    try:
        await ws.prepare(request)
        await receive_upload(ws, cmd, authorized)
    finally:
        clients.discard(ws)
        if ws.prepared:
            await ws.close()
    return ws


async def receive_upload(ws, cmd, authorized):
    async with slots:
        try:
            async with asyncio.timeout(15):
                header = await ws.receive_json()
                path = header["path"]
                action = header["action"]
                size = header.get("size", 0)
                validate(path)
                if (
                    not path
                    or (
                        action not in ("upload", "mkdir")
                        and not (
                            action == "download" and isinstance(cmd, HttpsEndpoint)
                        )
                    )
                    or type(size) is not int
                    or not 0 <= size < 2**53
                ):
                    raise ValueError
            if not authorized():
                return
            if action == "download":
                return await native_files.stream_download(ws, cmd, path, authorized)
            data = {"path": path, "action": action, "size": size}
            if isinstance(cmd, HttpsEndpoint) and header.get("progress") is True:
                data["progress"] = True
            await transfer(ws, cmd, data, authorized)
        except (ValueError, KeyError, TypeError, OSError, asyncio.IncompleteReadError):
            if not ws.closed:
                await ws.send_json({"error": 502})


async def transfer(ws, cmd, header, authorized):
    if isinstance(cmd, HttpsEndpoint):
        return await native_files.upload(ws, cmd, header, authorized)
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        if not authorized():
            return
        proc.stdin.write(json.dumps(header).encode() + b"\n")
        while True:
            async with asyncio.timeout(30):
                await proc.stdin.drain()
                reply = json.loads(await proc.stdout.readline())
                await ws.send_json(reply)
                if "received" not in reply:
                    return
                remaining = header["size"] - reply["received"]
                packet = await ws.receive()
                if not authorized():
                    return
                if (
                    packet.type == WSMsgType.TEXT
                    and packet.data == "commit"
                    and remaining == 0
                ):
                    proc.stdin.write(b"!")
                elif (
                    packet.type == WSMsgType.BINARY
                    and remaining > 0
                    and len(packet.data) == min(remaining, 262144)
                ):
                    proc.stdin.write(packet.data)
                else:
                    return
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.communicate()


async def run_git(*args, cwd=None, timeout=5):
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=cwd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except FileNotFoundError:
        return None, b""
    try:
        async with asyncio.timeout(timeout):
            out, _ = await proc.communicate()
    except TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.communicate()
        return None, b""
    return proc.returncode, out


def _git_dir_from_query(path):
    validate(path)
    target = os.path.realpath(os.path.expanduser(path or "~"))
    if target in ("/proc", "/sys", "/dev") or target.startswith(
        ("/proc/", "/sys/", "/dev/")
    ):
        raise web.HTTPForbidden()
    if not os.path.exists(target):
        raise web.HTTPNotFound()
    return os.path.dirname(target) if os.path.isfile(target) else target


def _safe_git_rel(root, rel):
    if (
        not rel
        or "\0" in rel
        or "\\" in rel
        or rel.startswith("/")
        or any(part in ("..", "") for part in rel.split("/"))
    ):
        raise web.HTTPBadRequest()
    full = os.path.realpath(os.path.join(root, rel))
    prefix = root if root.endswith("/") else root + "/"
    if not full.startswith(prefix):
        raise web.HTTPForbidden()
    return rel, full


async def git_request(request):
    action = request.match_info["action"]
    command(request)
    raw_path = request.query.get("path", "")
    try:
        directory = _git_dir_from_query(raw_path)
    except ValueError:
        raise web.HTTPBadRequest()
    if slots.locked():
        raise web.HTTPTooManyRequests()
    async with slots:
        code, top = await run_git("-C", directory, "rev-parse", "--show-toplevel")
        if code != 0 or not top:
            return web.json_response({"repo": False, "items": []})
        root = os.path.realpath(top.decode("utf-8", "surrogateescape").strip())
        if action == "git-status":
            bcode, bout = await run_git("-C", root, "branch", "--show-current")
            branch = (
                bout.decode("utf-8", "replace").strip() if bcode == 0 else ""
            )
            scode, sout = await run_git(
                "-C", root, "status", "--porcelain=v1", "-z", "-uall"
            )
            if scode != 0:
                return web.json_response({"repo": False, "items": []})
            parts = sout.split(b"\0")
            items = []
            i = 0
            truncated = False
            while i < len(parts):
                entry = parts[i]
                i += 1
                if not entry or len(entry) < 4:
                    continue
                xy = entry[:2].decode("ascii", "replace")
                rel = entry[3:].decode("utf-8", "replace")
                if xy[0] in ("R", "C") and i < len(parts):
                    i += 1
                if len(items) >= 500:
                    truncated = True
                    break
                items.append(
                    {
                        "path": rel,
                        "status": xy,
                        "staged": xy[0] not in (" ", "?"),
                        "unstaged": xy[1] != " ",
                    }
                )
            return web.json_response(
                {
                    "repo": True,
                    "root": root,
                    "branch": branch,
                    "items": items,
                    "truncated": truncated,
                }
            )
        rel, full = _safe_git_rel(root, request.query.get("file", ""))
        dcode, dout = await run_git(
            "-C",
            root,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "HEAD",
            "--",
            rel,
        )
        if dcode is None:
            raise web.HTTPServiceUnavailable()
        if not dout and dcode != 0:
            _, dout = await run_git(
                "-C", root, "diff", "--no-ext-diff", "--no-textconv", "--", rel
            )
        if not dout:
            ucode, uout = await run_git(
                "-C", root, "ls-files", "--others", "--exclude-standard", "--", rel
            )
            if ucode == 0 and uout and os.path.isfile(full):
                _, dout = await run_git(
                    "-C",
                    root,
                    "diff",
                    "--no-index",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--",
                    "/dev/null",
                    rel,
                )
        limit = 262144
        truncated = len(dout) > limit
        text = dout[:limit].decode("utf-8", "replace")
        return web.json_response(
            {"repo": True, "root": root, "file": rel, "diff": text, "truncated": truncated}
        )


def register(app):
    app.router.add_post("/api/{host}/native/download", native_download)
    app.router.add_get("/api/{host}/native/write", upload, allow_head=False)
    app.router.add_post("/api/{host}/files/{action:save|rename|delete}", file_request)
    app.router.add_get("/api/{host}/files/write", upload, allow_head=False)
    app.router.add_get(
        "/api/{host}/files/{action:git-status|git-diff}",
        git_request,
        allow_head=False,
    )
    app.router.add_get(
        "/api/{host}/files/{action:tree|preview|download}",
        file_request,
        allow_head=False,
    )
