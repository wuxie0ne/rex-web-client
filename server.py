import argparse
import asyncio
import json
import logging
import secrets
import time
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, WSMessageTypeError, web

import activity
import files
import local_login
import passwords
import session_ops
import task_checks
import tasks
import terminal_tools
import workspaces
from ade import gateway
from ade.endpoint import CredentialsRejected
from ade.responses import compress_json
from browser_assets import initial_asset, prepare_asset
from https_endpoint import HttpsEndpoint
from machines import REGISTRY, Machines
from passwords import PASSWORD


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
origin = "http://127.0.0.1:17835"
secure, cookie = login_cookie(origin)
sessions = {}
idle_locks = {}
streams = {}
codes = {}
SERVICE = web.AppKey("service", bool)
ADE_WEB_ORIGIN = web.AppKey("ade_web_origin", str)
LOGIN_COOKIE = web.RequestKey("login_cookie", tuple)
LOGIN_KEY = web.RequestKey("login_key", str)
HOST_ERRORS = (OSError, ClientError, ValueError, TypeError, RuntimeError, KeyError)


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
    # Track long-lived transports by browser login, independently of the host.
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


async def tree(request):
    h = host(request)
    try:
        endpoint = request.app[REGISTRY].ade[h]
        result = gateway.snapshot(await endpoint.request("terminals"))["tree"]
        resp = web.json_response(result)
        resp.headers["X-Host-Label"] = json.dumps(
            request.app[REGISTRY].rows[h]["label"], ensure_ascii=True
        )
        return resp
    except HOST_ERRORS as exc:
        print(h, "tree", type(exc).__name__, flush=True)
        raise web.HTTPServiceUnavailable()


async def cwd(request):
    h = host(request)
    sid = request.query.get("session_id", "")
    bid = request.query.get("block_id", "")
    if endpoint := request.app[REGISTRY].ade.get(h):
        try:
            row = await gateway.describe(endpoint, sid, bid)
            return web.json_response({"cwd": row["cwd"]})
        except HOST_ERRORS:
            raise web.HTTPServiceUnavailable()
    raise web.HTTPNotFound()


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
    read = partial(ade_snapshot, checks, h, request.app[REGISTRY].ade[h])
    return await activity.subscribe(request, h, read, HOST_ERRORS)


async def overview(request):
    h = host(request)
    label = request.app[REGISTRY].rows[h]["label"]
    try:
        data = await ade_snapshot(
            request.app[task_checks.CHECKS], h, request.app[REGISTRY].ade[h]
        )
        del data["tree"]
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
    h = host(request)
    sid, bid = request.query.get("session_id", ""), request.query.get("block_id", "")
    ade_endpoint = request.app[REGISTRY].ade.get(h)
    gateway.terminal_id(sid, bid)
    ws = web.WebSocketResponse(
        heartbeat=20,
        max_msg_size=(12 << 20) + 1,
        compress=True,
    )
    request[files.STREAM] = ws
    await ws.prepare(request)
    registry = request.app[REGISTRY]
    if registry.ade.get(h) is not ade_endpoint:
        await ws.close(code=4004)
        return ws
    clients = registry.clients.setdefault(h, set())
    clients.add(ws)
    try:
        await gateway.bridge(ws, ade_endpoint, sid, bid)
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
    try:
        yield
    finally:
        if broker:
            broker.close()
            await broker.wait_closed()


def make_app(*, service=False, registry=None):
    app = web.Application(middlewares=[guard], client_max_size=2048)
    app[SERVICE] = service
    app.cleanup_ctx.append(setup)
    machines = registry or Machines.gateway(config)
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
    app.router.add_get("/api/auth", auth)
    app.router.add_post("/api/idle", idle_activity)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/logout", logout)
    app.router.add_get("/api/password", password_settings, allow_head=False)
    app.router.add_post("/api/password", password_settings)
    app.router.add_get("/api/{host}/sessions", tree)
    app.router.add_post("/api/{host}/sessions", session_ops.manage)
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
    p.add_argument("--service", action="store_true")
    args = p.parse_args()
    try:
        config["port"] = ade_web_port(config.get("ade_web_port", 17835))
    except ValueError as exc:
        p.error(f"ade_web_port: {exc}")
    origin = f"http://127.0.0.1:{config['port']}".removesuffix(":80")
    secure, cookie = login_cookie(origin)
    if args.service:
        print("Get a one-use login code with 'mise run ade-web-login'")
    app = make_app(service=args.service, registry=Machines.gateway(config))
    if "ade_web_origin" in config:
        try:
            app[ADE_WEB_ORIGIN] = ade_web_origin(config["ade_web_origin"])
        except (TypeError, ValueError) as exc:
            p.error(f"ade_web_origin: {exc}")
        print("Private HTTPS access enabled via ade_web_origin", flush=True)
    web.run_app(
        app, host="127.0.0.1", port=config["port"], access_log=None, shutdown_timeout=2
    )
