"""Pair a gateway with the remote listener of a single execution host."""

import asyncio
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from weakref import WeakKeyDictionary

from aiohttp import web

import files
from https_endpoint import HttpsEndpoint

ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
LIFETIME = 300
ATTEMPTS = 5
MAX_GATEWAYS = 32
GRANT = web.RequestKey("paired_gateway", str)


def origin(value):
    if not isinstance(value, str):
        raise TypeError("Expected an HTTPS address")
    return HttpsEndpoint(value.strip().removesuffix("/")).origin.removesuffix(":443")


def normalize_code(value):
    if isinstance(value, str):
        compact = value.strip().upper().replace("-", "").replace(" ", "")
        if len(compact) == 16 and all(c in ALPHABET for c in compact):
            return compact
    raise ValueError("Invalid pairing code")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


async def body(request):
    try:
        value = await request.clone(client_max_size=1024).json()
    except (ValueError, LookupError):
        raise web.HTTPBadRequest() from None
    if not isinstance(value, dict):
        raise web.HTTPBadRequest()
    return value


def reply(**fields):
    return web.json_response(fields, headers={"Cache-Control": "no-store"})


class Pairing:
    """Only the local listener can issue a code. The remote one always requires auth."""

    def __init__(self, state):
        self.local = str(state / "host.sock")
        self.path = state / "gateways.json"
        self.grants = (
            set(json.loads(self.path.read_text())) if self.path.exists() else set()
        )
        self.streams = WeakKeyDictionary()
        self.code = None

    def save(self, grants):
        with tempfile.NamedTemporaryFile(
            mode="w", dir=self.path.parent, delete_on_close=False
        ) as f:
            json.dump(sorted(grants), f)
            f.close()
            os.replace(f.name, self.path)
        self.grants = grants

    def local_request(self, request):
        # Never trust Host, Origin or forwarded headers to identify this listener.
        transport = request.transport
        return (
            transport is not None and transport.get_extra_info("sockname") == self.local
        )

    def authorize(self, request):
        if request.path == "/v1/pair":
            return
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            raise web.HTTPUnauthorized()
        grant = digest(auth[7:])
        if grant not in self.grants:
            raise web.HTTPUnauthorized()
        request[GRANT] = grant
        request[files.AUTHORIZED] = lambda: grant in self.grants

    async def track(self, request, response):
        if GRANT in request and isinstance(response, web.WebSocketResponse):
            if request[GRANT] not in self.grants:
                if request.transport:
                    request.transport.close()
                return
            self.streams[response] = request[GRANT]

    async def revoke(self, grants):
        self.save(self.grants - grants)
        await asyncio.gather(
            *(
                ws.close(code=1008)
                for ws, key in list(self.streams.items())
                if key in grants
            ),
            return_exceptions=True,
        )

    async def admin(self, request):
        if not self.local_request(request):
            raise web.HTTPForbidden()
        data = await body(request)
        if data == {"revoke": True}:
            self.code = None
            await self.revoke(self.grants)
            return reply(revoked=True)
        try:
            self.origin = origin(data.get("origin"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest() from None
        if len(self.grants) >= MAX_GATEWAYS:
            raise web.HTTPConflict(reason="gateway_limit")
        self.code = "".join(secrets.choice(ALPHABET) for _ in range(16))
        self.deadline = time.monotonic() + LIFETIME
        self.remaining = ATTEMPTS
        return reply(code="-".join(self.code[i : i + 4] for i in range(0, 16, 4)))

    async def exchange(self, request):
        data = await body(request) if request.method == "POST" else None
        # No suspension between checking a code and consuming it. A second
        # gateway must never be able to exchange the same invitation.
        if not self.code or time.monotonic() >= self.deadline:
            self.code = None
            raise web.HTTPGone()
        if data is None:
            # Public selector. Catch a wrong address before sending the secret.
            return reply(service="ade", ticket=self.code[:4], origin=self.origin)
        if data.get("origin") != self.origin:
            raise web.HTTPConflict()
        token = data.get("token")
        if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
            raise web.HTTPBadRequest()
        try:
            code = normalize_code(data.get("code"))
        except ValueError:
            code = ""
        if not secrets.compare_digest(self.code, code):
            self.remaining -= 1
            if not self.remaining:
                self.code = None
            raise web.HTTPUnauthorized()
        self.code = None
        self.save(self.grants | {digest(token)})
        return reply(paired=True)

    async def unpair(self, request):
        if GRANT not in request:
            raise web.HTTPForbidden()
        await self.revoke({request[GRANT]})
        return reply(revoked=True)

    def install(self, app):
        app.router.add_post("/v1/pair/admin", self.admin)
        app.router.add_get("/v1/pair", self.exchange, allow_head=False)
        app.router.add_post("/v1/pair", self.exchange)
        app.router.add_post("/v1/unpair", self.unpair)
        app.on_response_prepare.append(self.track)
