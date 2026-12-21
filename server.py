import argparse
import asyncio
import json
import logging
import secrets
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, WSMessageTypeError, web

import activity
import attachments
import files
import local_login
import native_files
import passwords
import session_ops
from machines import REGISTRY, Machines
from passwords import PASSWORD
from probe import cli
from rexapi import TERM, RevisionError, Rex, TerminalGone, attach, blocks, frames


def login_cookie(browser_origin):
    # Browsers share cookies across ports. Use the public port, which can
    # differ from the loopback listener behind an HTTPS reverse proxy.
    site = urlsplit(browser_origin)
    secure = site.scheme == "https"
    name = "__Host-rwp" if secure else "rwp"
    if site.port is not None:
        name += f"-{site.port}"
    return secure, name


config = json.loads(
    Path(
        "config.json" if Path("config.json").exists() else "config.example.json"
    ).read_text()
)
origin = config["origin"]
secure, cookie = login_cookie(origin)
sessions = {}
streams = {}
codes = {}
temporary = set()
SERVICE = web.AppKey("service", bool)
TEMPORARY_HOSTS = web.AppKey("temporary_hosts", list)
REX_ERRORS = (OSError, ClientError, ValueError, TypeError, RuntimeError, KeyError)


@web.middleware
async def guard(request, handler):
    if request.host != urlsplit(origin).netloc:
        raise web.HTTPForbidden()
    if request.path.startswith("/api/"):
        if (
            request.method != "GET"
            or request.path.endswith(("/terminal", "/write", "/events"))
        ) and request.headers.get("Origin") != origin:
            raise web.HTTPForbidden()
        if (
            request.path != "/api/login"
            and sessions.get(request.cookies.get(cookie), 0) <= time.monotonic()
        ):
            raise web.HTTPUnauthorized()
    # Track long-lived transports by browser login, not by Rex host.
    if request.path.startswith("/api/") and request.path.endswith(
        ("/terminal", "/write", "/events")
    ):
        key = request.cookies[cookie]
        task = asyncio.current_task()
        connections = streams.setdefault(key, set())
        connections.add(task)
        deadline = sessions[key]
        request[files.AUTHORIZED] = lambda: (
            sessions.get(key) == deadline and time.monotonic() < deadline
        )
        try:
            async with asyncio.timeout_at(deadline) as lease:
                response = await handler(request)
        except TimeoutError:
            response = request.get(files.STREAM)
            if not lease.expired() or response is None or not response.prepared:
                raise
            await response.close()
        finally:
            connections.discard(task)
            if not connections:
                streams.pop(key, None)
    else:
        response = await handler(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'"
    )
    return response


async def auth(request):
    return web.Response(status=204)


def consume_code(value):
    return codes.pop(value.strip(), 0) > time.monotonic()


async def login(request):
    try:
        secret = (await request.read()).decode()
    except UnicodeError:
        raise web.HTTPBadRequest() from None
    if not consume_code(secret):
        store = request.app.get(PASSWORD)
        if store is None:
            raise web.HTTPForbidden()
        async with store.acquire():
            await store.verify(secret)
    for old, expiry in list(sessions.items()):
        if expiry <= time.monotonic():
            sessions.pop(old)
    key = secrets.token_urlsafe()
    sessions[key] = time.monotonic() + 8 * 3600
    resp = web.json_response(True)
    resp.set_cookie(
        cookie, key, secure=secure, httponly=True, samesite="Strict", max_age=28800
    )
    return resp


def revoke(key):
    sessions.pop(key, None)
    for task in tuple(streams.get(key, ())):
        task.cancel()


async def password_settings(request):
    store = request.app[PASSWORD]
    if request.method == "GET":
        return web.json_response({"configured": store.configured()})
    try:
        data = await request.json()
    except (ValueError, LookupError):
        raise web.HTTPBadRequest() from None
    if (
        not isinstance(data, dict)
        or not passwords.valid(data.get("password"))
        or not isinstance(data.get("current", ""), str)
    ):
        raise web.HTTPBadRequest()
    key = request.cookies[cookie]
    async with store.acquire():
        current = data.get("current", "")
        if store.configured() and not consume_code(current):
            await store.verify(current)
        salt = secrets.token_bytes(16)
        digest = await asyncio.to_thread(passwords.derive, data["password"], salt)
        # The browser may have logged out while scrypt ran in a worker.
        if sessions.get(key, 0) <= time.monotonic():
            raise web.HTTPUnauthorized()
        try:
            store.save(salt, digest)
        except OSError:
            raise web.HTTPInternalServerError() from None
        store.failures.clear()
        codes.clear()
        for other in list(sessions):
            if other != key:
                revoke(other)
    return web.Response(status=204)


async def logout(request):
    key = request.cookies[cookie]
    revoke(key)
    resp = web.Response(status=204)
    resp.del_cookie(cookie, secure=secure, httponly=True, samesite="Strict")
    return resp


def host(request):
    h = request.match_info["host"]
    if not request.app[REGISTRY].available(h):
        raise web.HTTPNotFound()
    return h


async def parallel_reads(items, read):
    # Bound task creation as well as outstanding requests, retaining Rex order.
    for start in range(0, len(items), 8):
        results = await asyncio.gather(
            *(read(item) for item in items[start : start + 8]), return_exceptions=True
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result
            yield result


async def session_views(r, scope="session"):
    async def fetch(session):
        sid = session["session_id"]
        try:
            return session, await r.call("session.view", session_id=sid)
        except RuntimeError:
            latest = await r.call("session.list")
            if any(row["session_id"] == sid for row in latest.get("sessions", [])):
                raise
            return None

    joined = await r.call("session.attach_all", event_scope=scope)
    async for pair in parallel_reads(joined.get("sessions") or [], fetch):
        if pair is not None and pair[0]["session_id"] not in native_files.active:
            yield pair


def tree_rows(views):
    result = []
    for s, v in views:
        sid = s["session_id"]
        items = [
            {
                "window": w["label"],
                "window_id": w["window_id"],
                "block_id": b["block_id"],
                "label": b["label"],
            }
            for w, b in blocks(v)
        ]
        result.append({"label": s["label"], "session_id": sid, "items": items})
    return result


async def tree(request):
    h = host(request)
    try:
        async with asyncio.timeout(20), Rex(await request.app[REGISTRY].path(h)) as r:
            result = tree_rows([pair async for pair in session_views(r)])
            resp = web.json_response(result)
            resp.headers["X-Host-Label"] = json.dumps(
                request.app[REGISTRY].rows[h]["label"], ensure_ascii=True
            )
            return resp
    except REX_ERRORS as exc:
        print(h, "tree", type(exc).__name__, flush=True)
        raise web.HTTPServiceUnavailable()


HARNESSES = {"codex", "pi", "agy", "claude", "gemini", "opencode", "aider"}


async def harness_title(r, ref, foreground, program, records):
    # Match the foreground process, never another conversation in the same cwd.
    reported = next(
        (
            i["title"]
            for i in records
            if i.get("title")
            and (i.get("effective_app") or i.get("app") or "").lower() == program
        ),
        "",
    )
    try:
        info = await r.call(TERM + ".title", **ref, args={})
    except RuntimeError:
        info = {}
    owner = info.get("owner")
    if not owner or all(owner.get(k) == foreground.get(k) for k in ("pid", "name")):
        title = activity.stable_title(info.get("title"))
        if title and title.lower() != program:
            return title
    return activity.stable_title(reported)


async def work_context(r, ref, *, abbreviate=True, records=None):
    # Keep argv, user IDs and ancestry off the browser API.
    try:
        process = await r.call(TERM + ".process", **ref, args={})
    except RuntimeError:
        return {}
    foreground = process.get("foreground") or {}
    child = process.get("child") or {}
    cwd = foreground.get("cwd") or child.get("cwd")
    home = process.get("home")
    if isinstance(cwd, str) and cwd.startswith("/"):
        if abbreviate and home and (cwd == home or cwd.startswith(home + "/")):
            cwd = "~" + cwd[len(home) :]
    else:
        cwd = ""
    program = foreground.get("name") or child.get("name") or ""
    if program == "node":
        tool = (foreground.get("argv0") or "").split("/")[-1]
        if tool in HARNESSES:
            program = tool
    result = {"cwd": cwd, "program": program}
    if records is not None and foreground and program.lower() in HARNESSES:
        result["harness_title"] = await harness_title(
            r, ref, foreground, program.lower(), records
        )
    return result


async def cwd(request):
    h = host(request)
    sid = request.query.get("session_id", "")
    bid = request.query.get("block_id", "")
    if not sid.startswith("session:") or not bid.startswith("block:"):
        raise web.HTTPBadRequest()
    try:
        async with asyncio.timeout(5), Rex(await request.app[REGISTRY].path(h)) as r:
            ref = await attach(r, sid, bid)
            context = await work_context(
                r, ref, abbreviate=request.query.get("strict") != "1"
            )
            if context.get("cwd"):
                return web.json_response({"cwd": context["cwd"]})
    except REX_ERRORS:
        pass
    if request.query.get("strict") == "1":
        raise web.HTTPServiceUnavailable()
    return web.json_response({"cwd": "~"})


async def program_status(r, ref):
    try:
        records = (await r.call(TERM + ".program_status", **ref, args={}))["records"]
    except RuntimeError:
        return []
    keys = (
        "effective_app",
        "app",
        "id",
        "title",
        "kind",
        "msg",
        "state",
        "progress",
        "updated_at",
    )
    return [{key: record[key] for key in keys if key in record} for record in records]


async def snapshot(r, version, previous=None, dirty=None, scope="all"):
    if previous is None or dirty is None:
        tree = tree_rows([pair async for pair in session_views(r, scope)])
        cached = {}
    else:
        tree = previous["tree"]
        cached = {
            row["block_id"]: row
            for row in previous["blocks"]
            if row["block_id"] not in dirty
        }
    panes = [
        (session, b)
        for session in tree
        for b in session["items"]
        if b["block_id"] not in cached
    ]

    async def describe(pane):
        session, b = pane
        ref = {"session_id": session["session_id"], "block_id": b["block_id"]}
        # Parallelize across panes. Pipelining both reads on a lone
        # pane increased latency on the measured SSH tunnel.
        records = await program_status(r, ref)
        return {
            **ref,
            "session": session["label"],
            "window": b["window"],
            "block": b["label"],
            "records": records,
            **await work_context(r, ref, records=records),
        }

    async for row in parallel_reads(panes, describe):
        cached[row["block_id"]] = row
    return {
        "tree": tree,
        "revision": version["api_revision"],
        "version": version["rex_version"],
        "blocks": [cached[b["block_id"]] for s in tree for b in s["items"]],
    }


async def events(request):
    return await activity.subscribe(request, host(request), snapshot, REX_ERRORS)


async def overview(request):
    h = host(request)
    label = request.app[REGISTRY].rows[h]["label"]
    try:
        async with asyncio.timeout(15), Rex(await request.app[REGISTRY].path(h)) as r:
            version = await r.call("server.version")
            data = await snapshot(r, version, scope="session")
            del data["tree"]
            return web.json_response({"label": label, **data})
    except RevisionError:
        return web.json_response({"label": label, "error": "revision"}, status=502)
    except REX_ERRORS:
        return web.json_response({"label": label, "error": "unavailable"}, status=503)


async def collect_inputs(ws, inbox, is_ready):
    """One pending batch per connection. Never wait to fill the first write."""
    batch = None
    size = 0
    while True:
        packet = await ws.receive()
        if not is_ready():
            return
        if packet.type == web.WSMsgType.BINARY:
            msg = packet.data
        elif packet.type == web.WSMsgType.TEXT:
            msg = json.loads(packet.data)
            if not isinstance(msg, dict):
                raise ValueError("message")
        else:
            return

        # Only append to a batch still owned by the single-slot queue.
        # Access, resize and attachment messages are strict ordering barriers.
        if isinstance(msg, dict) and msg.get("type") == "input":
            data = msg.get("data")
            if not isinstance(data, str) or len(data) > 16384:
                raise ValueError("input")
            if (
                batch is not None
                and not inbox.empty()
                and size + len(data) <= 16384
                and len(batch) < 128
            ):
                batch.append(data)
                size += len(data)
                continue
            batch = [data]
            size = len(data)
            await inbox.put(batch)
        else:
            batch = None
            await inbox.put(msg)


async def bridge(ws, r, h, sid, bid, *, registry=None):
    try:
        ref = await attach(r, sid, bid)
    except TerminalGone:
        await ws.send_json({"type": "exit"})
        return
    except RuntimeError:
        if any(
            item["session_id"] == sid
            for item in (await r.call("session.list")).get("sessions", [])
        ):
            raise
        await ws.send_json({"type": "exit"})
        return
    if ref != {"session_id": sid, "block_id": bid}:
        raise ValueError("noncanonical route")
    writable = False
    resizable = (h, sid, bid) in temporary
    ready = False

    async def output():
        nonlocal ready
        async for kind, payload in frames(r, ref):
            if kind == "resize":
                await ws.send_json(
                    {"type": kind, "cols": payload["cols"], "rows": payload["rows"]}
                )
            elif kind in ("snapshot", "output"):
                await ws.send_bytes((b"S" if kind == "snapshot" else b"D") + payload)
                if kind == "snapshot":
                    ready = True
                    await ws.send_json(
                        {"type": "ready", "writable": False, "resizable": resizable}
                    )
            elif kind == "child_exited":
                await ws.send_json({"type": "exit"})
                ready = False
                return

    probes = asyncio.Queue(maxsize=1)

    async def measure():
        while True:
            seq = await probes.get()
            try:
                await r.ping()
            except (OSError, RuntimeError, ClientError):
                # Loss of a latency sample alone must not interrupt the PTY.
                continue
            await ws.send_json({"type": "pong", "seq": seq})

    inbox = asyncio.Queue(maxsize=1)

    async def inputs():
        nonlocal writable
        next_probe = 0
        pending = None
        claimed = False
        claim = {"session_id": sid, "block_ids": [bid]}
        while True:
            msg = await inbox.get()
            if not ready:
                return
            if isinstance(msg, list):
                if not writable:
                    raise PermissionError()
                await r.call(TERM + ".write", **ref, args={"data": "".join(msg)})
                continue
            if isinstance(msg, bytes):
                if not writable or pending:
                    return
                if registry is None or not registry.has_files(h):
                    await ws.send_json({"type": "imageError"})
                    continue
                target = await attachments.recipient(r, ref)
                if not target:
                    await ws.send_json({"type": "imageError"})
                    continue
                try:
                    source = registry.alias(h)
                    path = await attachments.store(source, msg)
                except (ValueError, OSError, SyntaxError):
                    await ws.send_json({"type": "imageError"})
                    continue
                pending = (target, path, source)
                await ws.send_json({"type": "staged", "app": target[0]})
                continue
            if msg["type"] == "ping":
                seq = msg.get("seq")
                now = time.monotonic()
                if (
                    type(seq) is int
                    and 0 <= seq < 2**31
                    and now >= next_probe
                    and not probes.full()
                ):
                    probes.put_nowait(seq)
                    next_probe = now + 6
                continue
            if msg["type"] == "access" and msg.get("target") == {"host": h, **ref}:
                writable = msg.get("enabled") is True
                pending = None
                if claimed and not writable:
                    await r.call("session.disown_block", **claim)
                    claimed = False
                await ws.send_json({"type": "access", "writable": writable})
                continue
            if not writable:
                raise PermissionError()
            if msg["type"] == "cancelPaste":
                pending = None
                continue
            if msg["type"] == "paste" and pending:
                target, path, source = pending
                pending = None
                if (
                    not registry.has_files(h)
                    or registry.alias(h) != source
                    or target != await attachments.recipient(r, ref)
                ):
                    await ws.send_json({"type": "imageError"})
                    continue
                await r.call(
                    TERM + ".write",
                    **ref,
                    args={"data": "\x1b[200~" + path + "\x1b[201~"},
                )
                await ws.send_json({"type": "pasted", "app": target[0]})
            elif (
                (msg["type"] == "fit" or (resizable and msg["type"] == "resize"))
                and type(msg.get("cols")) is int
                and type(msg.get("rows")) is int
                and 10 <= msg["cols"] <= 600
                and 3 <= msg["rows"] <= 240
            ):
                state = await r.call("session.own_block", **claim, mode="request")
                claimed = (
                    bool(r.client_id) and state["blocks"][0].get("owner") == r.client_id
                )
                if not claimed:
                    await r.call("session.disown_block", **claim)
                    await ws.send_json({"type": "occupied"})
                    continue
                await r.call(
                    TERM + ".resize",
                    **ref,
                    args={"columns": msg["cols"], "rows": msg["rows"]},
                )
            else:
                raise ValueError("input")

    tasks = {asyncio.create_task(fn()): fn.__name__ for fn in (output, inputs, measure)}
    tasks[asyncio.create_task(collect_inputs(ws, inbox, lambda: ready))] = "receive"
    # Rex owns the control reader. Observe it, but leave cancellation to Rex.
    watched = {**tasks, r.reader: "control"}
    try:
        await asyncio.wait(watched, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # Several tasks may fail in the same loop turn or during cancellation.
        for task, operation in watched.items():
            if task.done() and not task.cancelled() and (exc := task.exception()):
                log_stream_error(h, operation, exc)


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
    h = host(request)
    sid, bid = request.query.get("session_id", ""), request.query.get("block_id", "")
    if not sid.startswith("session:") or not bid.startswith("block:"):
        raise web.HTTPBadRequest()
    ws = web.WebSocketResponse(
        heartbeat=20, max_msg_size=attachments.LIMIT + 1, compress=False
    )
    request[files.STREAM] = ws
    await ws.prepare(request)
    registry = request.app[REGISTRY]
    clients = registry.clients.setdefault(h, set())
    clients.add(ws)
    try:
        async with Rex(await registry.path(h)) as r:
            await bridge(
                ws,
                r,
                h,
                sid,
                bid,
                registry=registry,
            )
    except web.HTTPGone:
        await ws.close(code=4004)
    except REX_ERRORS as exc:
        log_stream_error(h, "attach", exc)
    finally:
        clients.discard(ws)
        await ws.close()
    return ws


async def assets(request):
    name = request.match_info.get("name", "index.html")
    if name in (
        "index.html",
        "app.js",
        "terminal.js",
        "feedback.js",
        "paint.js",
        "history.js",
        "workspace.js",
        "i18n.js",
        "sessions.js",
        "files.js",
        "transfers.js",
        "editor.bundle.js",
        "overview.js",
        "machines.js",
        "style.css",
        "decode.js",
        "images.js",
        "ghostty.wasm",
    ):
        return web.FileResponse(Path("static") / name)
    if name == "addon-webgl.js":
        return web.FileResponse(
            Path("node_modules/@xterm/addon-webgl/lib/addon-webgl.js")
        )
    if name == "addon-search.js":
        return web.FileResponse(
            Path("node_modules/@xterm/addon-search/lib/addon-search.js")
        )
    if name == "addon-fit.js":
        return web.FileResponse(Path("node_modules/@xterm/addon-fit/lib/addon-fit.js"))
    if name in ("mono.woff2", "bold.woff2", "font-license.txt"):
        root = Path("node_modules/@fontsource/jetbrains-mono")
        weight = "400" if name == "mono.woff2" else "700"
        return web.FileResponse(
            root / "LICENSE"
            if name.endswith(".txt")
            else root / "files" / f"jetbrains-mono-latin-{weight}-normal.woff2"
        )
    if name in ("xterm.js", "xterm.css"):
        return web.FileResponse(
            Path("node_modules/@xterm/xterm")
            / ("lib" if name.endswith(".js") else "css")
            / name
        )
    raise web.HTTPNotFound()


async def setup(app):
    broker = await local_login.listen(codes) if app[SERVICE] else None
    for _ in range(0 if broker else 3):
        code = secrets.token_urlsafe(16)
        codes[code] = float("inf")
        print("One-use login:", code, flush=True)
    owned = []
    try:
        for h in app[TEMPORARY_HOSTS]:
            if "url" in app[REGISTRY].rows.get(h, {}) or not app[REGISTRY].has_files(h):
                continue
            try:
                path = await app[REGISTRY].path(h)
                sid = await asyncio.to_thread(
                    cli,
                    path,
                    "new",
                    "test-" + secrets.token_hex(4),
                    "--shell=none",
                    "--",
                    "cat",
                )
            except REX_ERRORS + (subprocess.CalledProcessError,):
                print(h, "temporary session unavailable", flush=True)
                continue
            owned.append((path, sid))
            print("Temporary", h, sid, flush=True)
            try:
                async with Rex(path) as r:
                    ref = await attach(r, sid)
                    temporary.add((h, sid, ref["block_id"]))
            except REX_ERRORS:
                print(h, "temporary session left read-only", flush=True)
        yield
    finally:
        if broker:
            broker.close()
            await broker.wait_closed()
        for path, sid in owned:
            try:
                await asyncio.to_thread(cli, path, "kill", sid)
            except (OSError, subprocess.CalledProcessError):
                print("Manual cleanup needed", path, sid, flush=True)


def make_app(hosts, service=False, registry=None):
    app = web.Application(middlewares=[guard], client_max_size=2048)
    app[SERVICE] = service
    app[TEMPORARY_HOSTS] = hosts
    app.cleanup_ctx.append(setup)
    machines = registry or Machines(config)
    app[REGISTRY] = machines
    app[PASSWORD] = passwords.Password(machines.state.with_name("password.json"))
    app[activity.WATCHERS] = {}
    app.router.add_get("/api/{host}/events", events)
    app.on_shutdown.append(activity.shutdown)
    app.on_cleanup.append(machines.cleanup)
    app.router.add_get("/api/machines", machines.api)
    app.router.add_post("/api/machines", machines.api)
    files.register(app)
    app.router.add_get("/api/auth", auth)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/logout", logout)
    app.router.add_get("/api/password", password_settings, allow_head=False)
    app.router.add_post("/api/password", password_settings)
    app.router.add_get("/api/{host}/sessions", tree)
    app.router.add_post("/api/{host}/sessions", session_ops.manage)
    app.router.add_get("/api/{host}/overview", overview)
    app.router.add_get("/api/{host}/cwd", cwd)
    app.router.add_get("/api/{host}/terminal", terminal)
    app.router.add_get("/", assets)
    app.router.add_get("/{name}", assets)
    return app


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--temporary", nargs="+", default=[])
    p.add_argument("--service", action="store_true")
    args = p.parse_args()
    app = make_app(args.temporary, args.service)
    web.run_app(
        app, host="127.0.0.1", port=config["port"], access_log=None, shutdown_timeout=2
    )
