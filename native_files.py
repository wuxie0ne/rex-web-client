"""File transfers and empty directory creation through a disposable Rex FS block."""

import asyncio
import base64
import secrets
import tarfile
import tempfile
import uuid
from contextlib import asynccontextmanager
from urllib.parse import quote
from weakref import WeakValueDictionary

from aiohttp import ClientError, WSMsgType, web

from file_worker import validate
from rexapi import Rex

LIMIT = 64 << 20
CHUNK = 262144
FS = "com.superlogical.fs"
ERRORS = (
    RuntimeError,
    ClientError,
    OSError,
    ValueError,
    KeyError,
    TypeError,
    tarfile.TarError,
)
MESSAGES = {
    "not_found": 404,
    "too_large": 507,
    "permission_denied": 403,
    "forbidden": 403,
    "conflict": 409,
}
active = set()
_commit_locks = WeakValueDictionary()


def literal(path):
    validate(path)
    name = path.rsplit("/", 1)[-1]
    if (
        not name
        or path.startswith(("/proc/", "/dev/", "/sys/"))
        or path in ("/proc", "/dev", "/sys")
        or not path.startswith(("/", "~/"))
        or not path.isprintable()
        or any(c in path for c in "*?[]")
        or len(name.encode()) > 255
    ):
        raise ValueError("expected an absolute file path")
    return name


async def settle(operation):
    """Finish a bounded session lifecycle step even if its caller cancels."""
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


@asynccontextmanager
async def filesystem(endpoint):
    async with Rex(endpoint) as r:
        sid = None

        async def prepare():
            nonlocal sid
            created = await r.call(
                "session.create",
                label="rex-web-transfer-" + secrets.token_hex(8),
                initial_windows=[{"layout": {"block": {"flavor": FS + ".fs"}}}],
            )
            sid = created["session_id"]
            active.add(sid)
            # Rex returns conflict on destroy until this client has attached.
            # Finish both steps even if the pane loses input during creation.
            await r.call("session.attach", session_id=sid)
            return {
                "session_id": sid,
                "block_id": created["initial_windows"][0]["block_ids"][0],
            }

        try:
            ref = await settle(prepare())
            yield r, ref
        finally:
            if sid is not None:
                try:
                    await settle(r.call("session.destroy", session_id=sid))
                finally:
                    active.discard(sid)


async def begin(r, ref, op, **args):
    return await r.call(
        FS + "." + op + "_begin",
        **ref,
        args={**args, "ref": op + ":" + str(uuid.uuid4())},
    )


@asynccontextmanager
async def channel(r, meta):
    async with await r.connect("data", "rex.data.bytes.v1") as ws:
        await ws.send_bytes(b"\x01" + base64.urlsafe_b64decode(meta["ticket"] + "=="))
        reply = await ws.receive_bytes()
        if len(reply) != 32 or reply[0] != 129:
            raise ConnectionError("invalid bytes handshake")
        yield ws


async def finish(ws, sink=None, limit=0, progress=None):
    while True:
        msg = await ws.receive()
        if msg.type == WSMsgType.CLOSE and msg.data == 1000:
            return
        if msg.type != WSMsgType.BINARY or len(msg.data) > limit:
            raise ConnectionError("unexpected data stream")
        if msg.data:
            limit -= len(msg.data)
            await asyncio.to_thread(sink.write, msg.data)
            if progress:
                await progress(sink.tell())


def check_archive(buf, name, size):
    # No extraction. Only expose the byte range of the requested ordinary file.
    buf.seek(0)
    with tarfile.open(fileobj=buf, mode="r:") as archive:
        item = archive.next()
        if (
            not item
            or item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
            or item.name != name
            or item.size != size
            or item.sparse is not None
            or archive.next() is not None
        ):
            raise ValueError("unexpected tar entry")
        buf.seek(item.offset_data)


async def fetch_file(endpoint, path, buf, name, report=None):
    async with asyncio.timeout(120), filesystem(endpoint) as (r, ref):
        meta = await begin(r, ref, "download", paths=[path])
        size = meta["size"]
        if meta["entries"] != 1 or meta["roots"] != 1 or size < 0:
            raise ValueError
        if size > LIMIT:
            raise web.HTTPRequestEntityTooLarge(max_size=LIMIT, actual_size=size)

        async def progress(n):
            await report("receive", min(n, size), size)

        if report:
            await progress(0)
        async with channel(r, meta) as ws:
            await finish(ws, buf, size + 65536, progress if report else None)
        await asyncio.to_thread(check_archive, buf, name, size)
    return size


@asynccontextmanager
async def monitor(ws, authorized):
    # After the browser's final request, read CLOSE while the Rex leg runs.
    # Let filesystem() unwind normally so even a canceled transfer destroys its FS block.
    closed = asyncio.create_task(ws.receive())
    last = -CHUNK

    async def report(phase, n, total):
        nonlocal last
        if closed.done() or not authorized():
            raise PermissionError
        if n == 0 or n == total or n - last >= CHUNK:
            await ws.send_json({"phase": phase, "bytes": n, "total": total})
            last = n

    try:
        yield report
    finally:
        closed.cancel()
        await asyncio.gather(closed, return_exceptions=True)


async def stream_download(ws, endpoint, path, authorized):
    try:
        name = literal(path)
    except ValueError:
        return await ws.send_json({"error": 400})
    try:
        with tempfile.TemporaryFile(dir="/var/tmp") as buf:
            async with monitor(ws, authorized) as report:
                size = await fetch_file(endpoint, path, buf, name, report)
                await report("download", 0, size)
                while size:
                    part = await asyncio.to_thread(buf.read, min(CHUNK, size))
                    if not part or not authorized():
                        raise ConnectionError
                    await ws.send_bytes(part)
                    size -= len(part)
        await ws.send_json({"done": True})
    except web.HTTPRequestEntityTooLarge:
        await ws.send_json({"error": 413})
    except ERRORS as exc:
        if not ws.closed:
            await ws.send_json({"error": MESSAGES.get(str(exc), 502)})


async def download(request, endpoint, path):
    try:
        name = literal(path)
    except ValueError:
        raise web.HTTPBadRequest()
    with tempfile.TemporaryFile(dir="/var/tmp") as buf:
        try:
            size = await fetch_file(endpoint, path, buf, name)
        except ERRORS as exc:
            return web.Response(status=MESSAGES.get(str(exc), 502))
        response = web.StreamResponse(
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(name, safe=""),
                "Content-Length": str(size),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            }
        )
        await response.prepare(request)
        while size:
            part = await asyncio.to_thread(buf.read, min(CHUNK, size))
            if not part:
                raise ConnectionError("truncated file")
            await response.write(part)
            size -= len(part)
        return response


async def commit(endpoint, path, name, buf, size, authorized, report=None):
    # literal() already rejects repeated separators and dot components.
    # Hold a strong reference while waiting and writing, then let idle locks expire.
    key = (asyncio.get_running_loop(), endpoint, path)
    lock = _commit_locks.setdefault(key, asyncio.Lock())
    async with asyncio.timeout(120), lock:
        if not authorized():
            raise PermissionError
        return await _commit_locked(endpoint, path, name, buf, size, authorized, report)


async def _commit_locked(endpoint, path, name, buf, size, authorized, report):
    async with filesystem(endpoint) as (r, ref):
        try:
            await begin(r, ref, "download", paths=[path])
        except RuntimeError as exc:
            if str(exc) != "not_found":
                raise
        else:
            return {"error": 409}
        if not authorized():
            raise PermissionError
        if report:
            await report("send", 0, size)
        # Require an existing parent directory. Rex rev31 has no exclusive-create flag.
        meta = await begin(
            r,
            ref,
            "upload",
            path=path.rsplit("/", 1)[0] + "/",
            entries=1,
            roots=1,
            size=size,
        )
        async with channel(r, meta) as ws:
            entry = tarfile.TarInfo(name)
            # A missing stream represents an empty directory. Empty files
            # still have a stream. Clients never supply tar headers or modes.
            if buf is None:
                entry.type = tarfile.DIRTYPE
                entry.mode = 0o700
            else:
                entry.mode = 0o600
            entry.size = size
            await ws.send_bytes(entry.tobuf(format=tarfile.PAX_FORMAT))
            if buf is not None:
                buf.seek(0)
            while buf is not None and (
                part := await asyncio.to_thread(buf.read, 16384)
            ):
                if not authorized():
                    raise PermissionError
                await ws.send_bytes(part)
                if report:
                    await report("send", buf.tell(), size)
            if not authorized():
                raise PermissionError
            await ws.send_bytes(bytes((-size) % 512 + 1024))
            await ws.send_bytes(b"")
            await finish(ws)
    return {"done": True}


async def upload(ws, endpoint, header, authorized):
    path, size = header["path"], header["size"]
    try:
        name = literal(path)
    except ValueError:
        return await ws.send_json({"error": 400})
    if header["action"] == "mkdir" and size == 0:
        try:
            result = await commit(endpoint, path, name, None, 0, authorized)
        except ERRORS as exc:
            result = {"error": MESSAGES.get(str(exc), 502)}
        if not ws.closed:
            await ws.send_json(result)
        return
    if header["action"] != "upload" or size > LIMIT:
        return await ws.send_json({"error": 413 if size > LIMIT else 403})
    try:
        with tempfile.TemporaryFile(dir="/var/tmp") as buf:
            received = 0
            while True:
                await ws.send_json({"received": received})
                packet = await ws.receive(timeout=30)
                if not authorized():
                    return
                if received == size:
                    if packet.type != WSMsgType.TEXT or packet.data != "commit":
                        return
                    args = (endpoint, path, name, buf, size, authorized)
                    if header.get("progress"):
                        async with monitor(ws, authorized) as report:
                            result = await commit(*args, report)
                    else:
                        result = await commit(*args)
                    break
                if packet.type != WSMsgType.BINARY or len(packet.data) != min(
                    CHUNK, size - received
                ):
                    return
                await asyncio.to_thread(buf.write, packet.data)
                received += len(packet.data)
    except ERRORS as exc:
        result = {"error": MESSAGES.get(str(exc), 502)}
    if not ws.closed:
        await ws.send_json(result)
