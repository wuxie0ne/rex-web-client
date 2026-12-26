import argparse
import asyncio
import json
import logging
import secrets
import subprocess
import time
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, WSMessageTypeError, web

import activity
import attachments
import files
import git_review
import local_login
import native_files
import passwords
import rex_actions
import session_ops
import task_checks
import tasks
import terminal_tools
import workspaces
from ade import gateway
from ade.endpoint import CredentialsRejected
from ade.responses import compress_json
from browser_assets import initial_asset, prepare_asset
from machines import REGISTRY, Machines
from pane_control import PaneControl
from passwords import PASSWORD
from probe import cli
from rexapi import (
    TERM,
    HttpsEndpoint,
    RevisionError,
    Rex,
    TerminalGone,
    attach,
    blocks,
    frames,
)


def login_cookie(browser_origin):
    # Browsers share cookies across ports. Use the public port, which can
    # differ from the loopback listener behind an HTTPS reverse proxy.
    site = urlsplit(browser_origin)
    secure = site.scheme == "https"
    name = "__Host-rwp" if secure else "rwp"
    if site.port is not None:
        name += f"-{site.port}"
    return secure, name


def ade_web_origin(value):
    # Accept a copied Serve URL and match the browser's serialized Origin.
    if not isinstance(value, str):
        raise TypeError("expected an HTTPS origin")
    return HttpsEndpoint(value.removesuffix("/")).origin.removesuffix(":443")


def ade_web_port(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise ValueError("expected a TCP port between 1 and 65535")
    return value


config = json.loads(
    Path(
        "config.json" if Path("config.json").exists() else "config.example.json"
    ).read_text()
)
origin = config["origin"]
secure, cookie = login_cookie(origin)
sessions = {}
idle_locks = {}
streams = {}
reconnects = {}
codes = {}
temporary = set()
SERVICE = web.AppKey("service", bool)
TEMPORARY_HOSTS = web.AppKey("temporary_hosts", list)
ADE_WEB_ORIGIN = web.AppKey("ade_web_origin", str)
LOGIN_COOKIE = web.RequestKey("login_cookie", tuple)
LOGIN_KEY = web.RequestKey("login_key", str)
REX_ERRORS = (OSError, ClientError, ValueError, TypeError, RuntimeError, KeyError)


class IdleLock:
    """Only explicit browser activity can postpone the idle deadline."""

    def __init__(self, key, minutes, host):
        self.key = key
        self.host = host
        # A public generation marker keeps delayed updates from a previous
        # login from changing a new login that shares the browser cookie.
        self.tag = secrets.token_hex(12)
        self.last = time.monotonic()
        self.timer = None
        self.update(minutes, 0)

    def update(self, minutes, age):
        if self.timer:
            self.timer.cancel()
        self.minutes = minutes
        self.last = max(self.last, time.monotonic() - age)
        deadline = sessions[self.key]
        if minutes:
            deadline = min(deadline, self.last + minutes * 60)
        self.timer = asyncio.get_running_loop().call_at(deadline, revoke, self.key)

    def headers(self):
        return {
            "X-Rex-Login": self.tag,
            "X-Rex-Idle-Ms": str(int((time.monotonic() - self.last) * 1000)),
            "X-Rex-Lock-Minutes": str(self.minutes),
        }


def authorized(key):
    idle = idle_locks.get(key)
    now = time.monotonic()
    return sessions.get(key, 0) > now and (not idle or idle.timer.when() > now)


@web.middleware
async def guard(request, handler):
    # The proxy must preserve Host. Never derive an allowed origin from
    # forwarded headers or mix the HTTPS and loopback login contexts.
    if request.host == urlsplit(origin).netloc:
        expected, is_secure, name = origin, secure, cookie
    else:
        expected = request.app.get(ADE_WEB_ORIGIN)
        if not expected or request.host != urlsplit(expected).netloc:
            raise web.HTTPForbidden()
        is_secure, name = login_cookie(expected)
    if request.path.startswith("/api/"):
        if (
            request.method != "GET"
            or request.path.endswith(("/terminal", "/write", "/events"))
        ) and request.headers.get("Origin") != expected:
            raise web.HTTPForbidden()
        request[LOGIN_COOKIE] = is_secure, name
        if request.path != "/api/login":
            key = request.cookies.get(name)
            idle = idle_locks.get(key)
            if not authorized(key) or (idle and idle.host != request.host):
                raise web.HTTPUnauthorized()
            request[LOGIN_KEY] = key
            deadline = sessions[key]
            request[files.AUTHORIZED] = lambda: (
                sessions.get(key) == deadline and authorized(key)
            )
    # Track long-lived transports by browser login, not by Rex host.
    if request.path.startswith("/api/") and request.path.endswith(
        ("/terminal", "/write", "/events")
    ):
        task = asyncio.current_task()
        connections = streams.setdefault(key, set())
        connections.add(task)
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
    # A slow host read can outlive a browser login. Streaming handlers have
    # their own revocation checks after response headers have been sent.
    if (
        request.method in ("GET", "HEAD")
        and not response.prepared
        and files.AUTHORIZED in request
        and not request[files.AUTHORIZED]()
    ):
        raise web.HTTPUnauthorized()
    # API routes can also serve files. Cache only the public asset allowlist.
    if handler is assets:
        prepare_asset(request, response)
    else:
        response.headers["Cache-Control"] = "no-store"
        if files.AUTHORIZED in request:
            compress_json(request, response)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'"
    )
    return response


async def auth(request):
    idle = idle_locks.get(request[LOGIN_KEY])
    return web.Response(status=204, headers=idle.headers() if idle else None)


async def idle_activity(request):
    key = request[LOGIN_KEY]
    try:
        body = await request.json()
    except (ValueError, LookupError):
        raise web.HTTPBadRequest() from None
    idle = idle_locks.get(key)
    if not idle or not authorized(key):
        raise web.HTTPUnauthorized()
    if not isinstance(body, dict) or body.get("login") != idle.tag:
        raise web.HTTPConflict()
    if body.get("lock") is True:
        revoke(key)
    else:
        minutes = body.get("minutes", idle.minutes)
        age = body.get("age", 0)
        if not (
            type(minutes) is int
            and 0 <= minutes <= 480
            and type(age) is int
            and 0 <= age <= 28800000
        ):
            raise web.HTTPBadRequest()
        idle.update(minutes, age / 1000)
    return web.Response(status=204)


def consume_code(value):
    return codes.pop(value.strip(), 0) > time.monotonic()


async def login(request):
    try:
        minutes = int(request.headers.get("X-Rex-Lock-Minutes", "60"))
        if not 0 <= minutes <= 480:
            raise web.HTTPBadRequest()
    except ValueError:
        raise web.HTTPBadRequest() from None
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
            revoke(old)
    key = secrets.token_urlsafe()
    sessions[key] = time.monotonic() + 8 * 3600
    idle = idle_locks[key] = IdleLock(key, minutes, request.host)
    resp = web.json_response(True, headers=idle.headers())
    is_secure, name = request[LOGIN_COOKIE]
    resp.set_cookie(
        name, key, secure=is_secure, httponly=True, samesite="Strict", max_age=28800
    )
    return resp


def revoke(key):
    sessions.pop(key, None)
    if idle := idle_locks.pop(key, None):
        idle.timer.cancel()
    for route in list(reconnects):
        if route[0] == key:
            reconnects.pop(route)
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
    key = request[LOGIN_KEY]
    async with store.acquire():
        current = data.get("current", "")
        if store.configured() and not consume_code(current):
            await store.verify(current)
        salt = secrets.token_bytes(16)
        digest = await asyncio.to_thread(passwords.derive, data["password"], salt)
        # The browser may have logged out while scrypt ran in a worker.
        if not authorized(key):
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
    revoke(request[LOGIN_KEY])
    resp = web.Response(status=204)
    is_secure, name = request[LOGIN_COOKIE]
    resp.del_cookie(name, secure=is_secure, httponly=True, samesite="Strict")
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
        if endpoint := request.app[REGISTRY].ade.get(h):
            result = gateway.snapshot(await endpoint.request("terminals"))["tree"]
        else:
            async with (
                asyncio.timeout(20),
                Rex(await request.app[REGISTRY].path(h)) as r,
            ):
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
    if (code := task_checks.exit_code(process)) is not None:
        result["exit_code"] = code
    if records is not None and foreground and program.lower() in HARNESSES:
        result["harness_title"] = await harness_title(
            r, ref, foreground, program.lower(), records
        )
    return result


async def cwd(request):
    h = host(request)
    sid = request.query.get("session_id", "")
    bid = request.query.get("block_id", "")
    if endpoint := request.app[REGISTRY].ade.get(h):
        try:
            row = await gateway.describe(endpoint, sid, bid)
            return web.json_response({"cwd": row["cwd"]})
        except REX_ERRORS:
            raise web.HTTPServiceUnavailable()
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
        # pane increased latency on the measured remote connection.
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


async def host_snapshot(checks, h, r, version, previous=None, dirty=None, scope="all"):
    tracked = checks.tracked(h)
    data = await snapshot(r, version, previous, dirty, scope)
    await checks.observe(tracked, data["blocks"], full=dirty is None)
    return data


async def ade_snapshot(checks, h, endpoint, payload=None):
    tracked = checks.tracked(h)
    # A pushed snapshot may have been queued before a check was launched.
    # Only a fresh read started after tracking that check can prove it gone.
    if payload is not None and tracked:
        present = {row["id"] for row in payload["terminals"]}
        if any(run["target"]["block_id"] not in present for run in tracked):
            payload = None
    if payload is None:
        payload = await endpoint.request("terminals")
    data = gateway.snapshot(payload)
    await checks.observe(tracked, data["blocks"], full=True)
    return data


async def events(request):
    h = host(request)
    checks = request.app[task_checks.CHECKS]
    if endpoint := request.app[REGISTRY].ade.get(h):
        read = partial(ade_snapshot, checks, h, endpoint)
    else:
        read = partial(host_snapshot, checks, h)
    return await activity.subscribe(request, h, read, REX_ERRORS)


async def overview(request):
    h = host(request)
    label = request.app[REGISTRY].rows[h]["label"]
    try:
        if endpoint := request.app[REGISTRY].ade.get(h):
            data = await ade_snapshot(request.app[task_checks.CHECKS], h, endpoint)
            del data["tree"]
            return web.json_response({"label": label, **data})
        async with asyncio.timeout(15), Rex(await request.app[REGISTRY].path(h)) as r:
            version = await r.call("server.version")
            data = await host_snapshot(
                request.app[task_checks.CHECKS], h, r, version, scope="session"
            )
            del data["tree"]
            return web.json_response({"label": label, **data})
    except CredentialsRejected:
        return web.json_response({"label": label, "error": "credentials"}, status=502)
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


async def bridge(ws, r, h, sid, bid, *, image_allowed=None, local_input=False):
    try:
        ref = await attach(r, sid, bid, issue_ticket=True)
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
    control = PaneControl(ws, r, ref)
    resizable = (h, sid, bid) in temporary
    pending = staging = None

    def cancel_image():
        nonlocal pending
        pending = None
        if staging and not staging.done() and not staging.cancelling():
            staging.cancel()

    async def stage_image(data):
        nonlocal pending

        def allowed():
            return control.writable and image_allowed() and not ws.closed

        try:
            target = await attachments.recipient(r, ref)
            if not target:
                await ws.send_json({"type": "imageError"})
                return
            async with asyncio.timeout(60):
                path = await attachments.store(r.path, data, allowed)
            if allowed():
                pending = (target, path)
                await ws.send_json({"type": "staged", "app": target[0]})
        except native_files.ERRORS:
            if allowed():
                await ws.send_json({"type": "imageError", "reason": "upload"})

    discover = asyncio.Event()
    if r.resumed is True:
        # The control client's identity may survive, its input grant may not.
        await control.release(force=True)

    async def port_discovery():
        # Start once the terminal is visible. Do not put a process scan on
        # the critical path for the first snapshot, access or keystrokes.
        await discover.wait()
        try:
            result = await terminal_tools.list_ports(r, ref)
            if control.ready:
                await ws.send_json({"type": "ports", "count": len(result["ports"])})
        except (
            RuntimeError,
            KeyError,
            TypeError,
            ValueError,
            web.HTTPException,
            TimeoutError,
        ):
            pass
        # Subsequent changes arrive on the shared activity subscription.

    async def output():
        async for kind, payload in frames(r, ref):
            if kind == "resize":
                if "owner" in payload:
                    control.ownership(payload["owner"])
                await ws.send_json(
                    {"type": kind, "cols": payload["cols"], "rows": payload["rows"]}
                )
            elif kind in ("snapshot", "output"):
                await ws.send_bytes((b"S" if kind == "snapshot" else b"D") + payload)
                if kind == "snapshot":
                    control.ready = True
                    control.writable = local_input
                    await ws.send_json(
                        {
                            "type": "ready",
                            "writable": control.writable,
                            **({"local_input": True} if local_input else {}),
                            "resizable": resizable,
                            "owner": control.owner,
                        }
                    )
            elif kind == "interrupted":
                cancel_image()
                await control.interrupt()
            elif kind == "resumed":
                control.ready = True
                await ws.send_json(
                    {"type": "resumed", "owner": control.owner, "epoch": control.epoch}
                )
            elif kind == "child_exited":
                await ws.send_json({"type": "exit", "code": payload.get("exit_code")})
                control.ready = False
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
        nonlocal pending, staging
        next_probe = 0
        while True:
            msg = await inbox.get()
            if not control.ready:
                continue
            # The browser may still be sending keys, fit or theme updates
            # when the output leg drops. This ordered queue makes the first
            # matching access request a barrier. Never replay earlier input.
            if control.awaiting_access and not (
                isinstance(msg, dict) and msg.get("type") in ("access", "ping", "ports")
            ):
                continue
            if isinstance(msg, list):
                if not control.writable:
                    raise PermissionError()
                await r.call(TERM + ".write", **ref, args={"data": "".join(msg)})
                continue
            if isinstance(msg, bytes):
                if (
                    not control.writable
                    or pending
                    or (staging and not staging.done())
                    or image_allowed is None
                    or not image_allowed()
                ):
                    await ws.send_json({"type": "imageError"})
                    continue
                # Keep processing input and access changes during remote uploads.
                staging = asyncio.create_task(stage_image(msg))
                continue
            if msg["type"] == "ports":
                discover.set()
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
                cancel_image()
                await control.access(msg)
                continue
            if not control.writable:
                raise PermissionError()
            if msg["type"] == "theme":
                control.set_theme(msg.get("scheme"))
            elif msg["type"] == "release":
                await control.release()
            elif msg["type"] == "cancelPaste":
                cancel_image()
                continue
            elif msg["type"] == "paste":
                if not pending:
                    await ws.send_json({"type": "imageError"})
                    continue
                target, path = pending
                pending = None
                if (
                    target != await attachments.recipient(r, ref)
                    or not control.writable
                    or not image_allowed()
                ):
                    await ws.send_json({"type": "imageError"})
                    continue
                await r.call(
                    TERM + ".write",
                    **ref,
                    args={"data": "\x1b[200~" + path + "\x1b[201~"},
                )
                await ws.send_json({"type": "pasted", "app": target[0]})
            elif msg["type"] in ("fit", "take") or (
                resizable and msg["type"] == "resize"
            ):
                await control.resize(msg)
            else:
                raise ValueError("input")

    tasks = {
        asyncio.create_task(fn()): fn.__name__
        for fn in (output, inputs, measure, control.ownership_events)
    }
    receive = collect_inputs(
        ws, inbox, lambda: control.ready or control.awaiting_access
    )
    tasks[asyncio.create_task(receive)] = "receive"
    lookup = asyncio.create_task(port_discovery())
    # Rex owns the control reader. Observe it, but leave cancellation to Rex.
    watched = {**tasks, r.reader: "control"}
    try:
        await asyncio.wait(watched, return_when=asyncio.FIRST_COMPLETED)
    finally:
        lookup.cancel()
        cancel_image()
        for task in tasks:
            task.cancel()
        if staging:
            tasks[staging] = "image"
            watched[staging] = "image"
        await asyncio.gather(lookup, *tasks, return_exceptions=True)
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
    ade_endpoint = request.app[REGISTRY].ade.get(h)
    if ade_endpoint:
        gateway.terminal_id(sid, bid)
    elif not sid.startswith("session:") or not bid.startswith("block:"):
        raise web.HTTPBadRequest()
    ws = web.WebSocketResponse(
        heartbeat=20,
        max_msg_size=attachments.LIMIT + 1,
        compress=True,
    )
    request[files.STREAM] = ws
    await ws.prepare(request)
    registry = request.app[REGISTRY]
    if ade_endpoint and registry.ade.get(h) is not ade_endpoint:
        await ws.close(code=4004)
        return ws
    clients = registry.clients.setdefault(h, set())
    clients.add(ws)
    try:
        if ade_endpoint:
            await gateway.bridge(
                ws,
                ade_endpoint,
                h,
                sid,
                bid,
                write=request.query.get("write") == bid,
                local_input=request.query.get("local_input") == "1",
            )
            return ws
        endpoint = await registry.path(h)
        connection = request.query.get("connection", "")
        route = (request[LOGIN_KEY], h, sid, bid, endpoint, connection)
        # A failed dial has not consumed the token. Keep it until a welcome
        # arrives or its original expiry elapses, even across several retries.
        previous = reconnects.get(route)
        async with Rex(endpoint, reconnect_token=previous) as r:
            if previous and reconnects.get(route) == previous:
                del reconnects[route]
            await bridge(
                ws,
                r,
                h,
                sid,
                bid,
                local_input=request.query.get("local_input") == "1",
                image_allowed=lambda: (
                    (h == registry.local or isinstance(endpoint, HttpsEndpoint))
                    and request[files.AUTHORIZED]()
                    and registry.clients.get(h) is clients
                    and registry.available(h)
                ),
            )
            if (
                r.reader.done()
                and r.reconnect_token
                and not ws.closed
                and session_ops.KEY.fullmatch(connection)
                and request[files.AUTHORIZED]()
            ):
                # Upstream failures only. The opaque token never leaves this
                # process and a retry must match the same tab, login and route.
                token = r.reconnect_token
                reconnects[route] = token

                def expire():
                    if reconnects.get(route) == token:
                        del reconnects[route]

                asyncio.get_running_loop().call_later(30, expire)
    except web.HTTPGone:
        await ws.close(code=4004)
    except CredentialsRejected:
        await ws.close(code=CredentialsRejected.close_code)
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
        "pane-start.js",
        "agent-dialog.js",
        "agent-delivery.js",
        "agent-permission.js",
        "agent-plan.js",
        "agent-reports.js",
        "review-notes.js",
        "review-checks.js",
        "review-checks.css",
        "agent-fixed-review.js",
        "agent-review-updates.js",
        "report-locations.js",
        "quoted-draft.js",
        "agent-handoff.js",
        "agent-handoff.css",
        "agents.js",
        "agents-store.js",
        "agents.css",
        "agent-dialog.css",
        "views.js",
        "resources.js",
        "reference-reader.js",
        "source-preview.js",
        "task-references.js",
        "task-references.css",
        "resources.css",
        "links.js",
        "rex-actions.js",
        "terminal.js",
        "feedback.js",
        "paint.js",
        "history.js",
        "workspace.js",
        "tabs.js",
        "tab-preview.js",
        "pane-history.js",
        "tab-preview.css",
        "workspaces.js",
        "layout-sync.js",
        "idle.js",
        "arrange.js",
        "i18n.js",
        "sessions.js",
        "file-finder.js",
        "commands.js",
        "terminal-tools.js",
        "paths.js",
        "draft-suggestions.js",
        "tools.css",
        "files.js",
        "inspector.js",
        "inspector.css",
        "inline-comments.js",
        "changes.js",
        "patch-lines.js",
        "transfers.js",
        "editor.bundle.js",
        "task-store.js",
        "task-checks.js",
        "check-peek.js",
        "check-peek.css",
        "task-panes.js",
        "tasks.js",
        "task-form.js",
        "tasks.css",
        "triage.js",
        "overview.js",
        "machines.js",
        "style.css",
        "decode.js",
        "images.js",
        "engines.js",
        "xterm-engine.js",
        "ghostty-engine.js",
        "ghostty-web.js",
        "ghostty-web.LICENSE",
        "ghostty.wasm",
        "ghostty.LICENSE",
        "mono.woff2",
        "bold.woff2",
        "symbols.woff2",
        "nerd.woff2",
        "nerd.LICENSE",
    ):
        return await initial_asset(request, name)
    if name in (
        "xterm.mjs",
        "addon-webgl.mjs",
        "addon-search.mjs",
        "addon-fit.mjs",
    ):
        return web.FileResponse(
            Path("node_modules/@xterm") / Path(name).stem / "lib" / name
        )
    if name == "font-license.txt":
        return web.FileResponse(Path("node_modules/@fontsource/jetbrains-mono/LICENSE"))
    if name == "xterm.css":
        return web.FileResponse(Path("node_modules/@xterm/xterm/css/xterm.css"))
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
            if h != app[REGISTRY].local:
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
    layouts = workspaces.Workspaces(machines.state.with_name("workspaces.json"))

    async def bootstrap(request):
        # Both snapshots are local. Never wait for remote probes or start a
        # session while answering the first authenticated browser request.
        workspaces.require_layout_support(request, layouts.snapshot["workspaces"])
        idle = idle_locks.get(request[LOGIN_KEY])
        return web.json_response(
            {"layout": layouts.snapshot, "fleet": machines.view()},
            headers=idle.headers() if idle else None,
        )

    app.router.add_get("/api/bootstrap", bootstrap, allow_head=False)
    app.router.add_get("/api/workspaces", layouts.api, allow_head=False)
    app.router.add_post("/api/workspaces", layouts.api)
    app.router.add_get("/api/sync/workspaces/events", layouts.events)
    app.on_shutdown.append(layouts.shutdown)
    task_checks.register(
        app, tasks.register(app, machines.state.with_name("tasks.json"))
    )
    app[PASSWORD] = passwords.Password(machines.state.with_name("password.json"))
    app[activity.WATCHERS] = {}
    app.router.add_get("/api/{host}/events", events)
    app.on_shutdown.append(activity.shutdown)
    app.on_startup.append(machines.start)
    app.on_cleanup.append(machines.cleanup)
    app.router.add_get("/api/ade/{host}/agents", gateway.agents, allow_head=False)
    app.router.add_post("/api/ade/{host}/agents", gateway.agents)
    app.router.add_get("/api/machines", machines.api)
    app.router.add_post("/api/machines", machines.api)
    files.register(app)
    git_review.register(app)
    app.router.add_get("/api/auth", auth)
    app.router.add_post("/api/idle", idle_activity)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/logout", logout)
    app.router.add_get("/api/password", password_settings, allow_head=False)
    app.router.add_post("/api/password", password_settings)
    app.router.add_get("/api/{host}/sessions", tree)
    app.router.add_post(
        "/api/{host}/rex-actions", rex_actions.Actions(LOGIN_KEY).handle
    )
    app.router.add_post("/api/{host}/sessions", session_ops.manage)
    app.router.add_get("/api/{host}/sessions/write", session_ops.close_with_undo)
    app.router.add_get("/api/{host}/overview", overview)
    app.router.add_get("/api/{host}/cwd", cwd)
    app.router.add_get("/api/{host}/terminal", terminal)
    app.router.add_get(
        "/api/{host}/terminal/{action:tree|preview|download|capture|info}",
        terminal_tools.handle,
        allow_head=False,
    )
    app.router.add_get("/", assets)
    app.router.add_get("/{name}", assets)
    return app


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--temporary", nargs="+", default=[])
    p.add_argument("--service", action="store_true")
    profiles = p.add_mutually_exclusive_group()
    profiles.add_argument(
        "--ade", action="store_true", help="Use the local ADE preview profile"
    )
    profiles.add_argument(
        "--standalone", action="store_true", help="Use only independent ADE hosts"
    )
    args = p.parse_args()
    registry = None
    if args.ade or args.standalone:
        # Separate origins keep first-time layout imports, pending edits and
        # browser drafts from crossing between the two server-side profiles.
        if args.standalone:
            try:
                config["port"] = ade_web_port(config.get("ade_web_port", 17835))
            except ValueError as exc:
                p.error(f"ade_web_port: {exc}")
        else:
            config["port"] = 17834
        # Match the browser's Host and Origin for the default HTTP port.
        origin = config["origin"] = f"http://127.0.0.1:{config['port']}".removesuffix(
            ":80"
        )
        secure, cookie = login_cookie(origin)
        registry = Machines.preview(config, standalone=args.standalone)
        local_login.ADDRESS = (
            local_login.STANDALONE_ADDRESS
            if args.standalone
            else local_login.ADE_ADDRESS
        )
        if args.service:
            task = "ade-web-login" if args.standalone else "ade-login"
            print(
                f"Get a one-use login code in another terminal with 'mise run {task}'"
            )
    app = make_app(args.temporary, args.service, registry)
    if args.standalone and "ade_web_origin" in config:
        try:
            app[ADE_WEB_ORIGIN] = ade_web_origin(config["ade_web_origin"])
        except (TypeError, ValueError) as exc:
            p.error(f"ade_web_origin: {exc}")
        print("Private HTTPS access enabled via ade_web_origin", flush=True)
    web.run_app(
        app, host="127.0.0.1", port=config["port"], access_log=None, shutdown_timeout=2
    )
