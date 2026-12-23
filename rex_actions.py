"""Explicit, single-use invocation of configured Rex server actions."""

import asyncio
import hashlib
import json
import secrets
from time import monotonic
from typing import NamedTuple

from aiohttp import web

import files
from machines import REGISTRY
from rexapi import Rex, TerminalGone, attach
from tasks import rex_block

TTL = 60
LIMIT = 128


class Scope(NamedTuple):
    login: str
    host: str
    session: str
    block: str
    revision: str
    allowed: tuple[str, ...]


class Ticket(NamedTuple):
    expires: float
    scope: Scope
    signature: bytes


def visible(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 256
        and value.isprintable()
        and not value.isspace()
    )


def catalog(keymap, allowed):
    # Rex keeps the last valid definitions after a failed config reload.
    if keymap.get("diagnostics", []) != []:
        raise web.HTTPConflict()
    actions = {}
    definitions = {}
    seen = set()
    for item in keymap.get("actions", []):
        name = item.get("name")
        if name not in allowed:
            continue
        if name in seen:
            raise web.HTTPConflict()
        seen.add(name)
        if item.get("kind") != "lua" or "args" in item:
            continue
        title, source = item.get("title"), item.get("source")
        if visible(name) and visible(title) and visible(source):
            actions[name] = {
                "name": name,
                "title": title,
                "source": source.rsplit("/", 1)[-1],
            }
            definitions[name] = item

    config = keymap["config"]
    if actions and not (
        config.get("exists", True) is True
        and visible(config.get("instance_id"))
        and type(config.get("generation")) is int
        and config["generation"] > 0
        and visible(config.get("hash"))
    ):
        raise web.HTTPConflict()
    # Bind the full definitions and server incarnation without retaining paths,
    # descriptions or other private configuration in the ticket cache.
    encoded = json.dumps([config, definitions], sort_keys=True, allow_nan=False)
    return actions, hashlib.sha256(encoded.encode()).digest()


class Actions:
    def __init__(self, login_key):
        self.login_key = login_key
        self.pending = {}

    def issue(self, scope, signature):
        now = monotonic()
        while self.pending:
            first = next(iter(self.pending))
            if len(self.pending) < LIMIT and self.pending[first].expires > now:
                break
            del self.pending[first]
        token = secrets.token_urlsafe(24)
        self.pending[token] = Ticket(now + TTL, scope, signature)
        return token

    async def handle(self, request):
        try:
            data = await request.clone(client_max_size=2048).json()
        except (ValueError, LookupError, RecursionError, web.HTTPClientError):
            raise web.HTTPBadRequest() from None
        if not isinstance(data, dict) or not all(
            isinstance(v, str) and v for v in data.values()
        ):
            raise web.HTTPBadRequest()
        run = data.get("op") == "run"
        fields = {"op", "session_id", "block_id"}
        if run:
            fields.update({"name", "ticket"})
        elif data.get("op") != "list":
            raise web.HTTPBadRequest()
        if data.keys() != fields or not rex_block(data["session_id"], data["block_id"]):
            raise web.HTTPBadRequest()

        # Consume before opening a connection. Even two simultaneous clicks
        # must never issue two calls, including when the first reply is lost.
        ticket = self.pending.pop(data["ticket"], None) if run else None
        host = request.match_info["host"]
        registry = request.app[REGISTRY]
        sid, bid = data["session_id"], data["block_id"]

        def scope():
            if not request[files.AUTHORIZED]():
                raise web.HTTPUnauthorized()
            allowed = registry.allowed_actions(host)
            if not allowed or (run and data["name"] not in allowed):
                raise web.HTTPForbidden()
            if run and (not ticket or ticket.expires <= monotonic()):
                raise web.HTTPConflict()
            return Scope(
                request[self.login_key], host, sid, bid, registry.revision, allowed
            )

        initial = scope()
        if run and ticket.scope != initial:
            raise web.HTTPConflict()
        sent = False
        try:
            async with (
                asyncio.timeout(20 if run else 12),
                Rex(await registry.path(host)) as rex,
            ):
                ref = await attach(rex, sid, bid)
                if ref != {"session_id": sid, "block_id": bid}:
                    raise web.HTTPNotFound()
                keymap = await rex.call("client.keymap", server_actions="configured")
                actions, signature = catalog(keymap, initial.allowed)
                if run:
                    if scope() != initial or signature != ticket.signature:
                        raise web.HTTPConflict()
                    if data["name"] not in actions:
                        raise web.HTTPForbidden()
                    if not request.transport or request.transport.is_closing():
                        raise web.HTTPConflict()
                    sent = True
                    reply = await rex.call(
                        "client.action", **ref, action=data["name"], origin="palette"
                    )
                    queued = reply["client_actions"]
                    if not isinstance(queued, list):
                        raise ValueError()
                    return web.json_response(
                        {"outcome": "client_actions" if queued else "completed"}
                    )
        except Exception as exc:
            # Lua may have produced effects before an error, even an RPC
            # rejection. Never replay it or expose results/client commands.
            if sent:
                return web.json_response({"outcome": "unknown"})
            if isinstance(exc, web.HTTPException):
                raise
            if isinstance(exc, TerminalGone) or (
                isinstance(exc, RuntimeError) and str(exc) == "session_not_found"
            ):
                raise web.HTTPNotFound() from None
            raise web.HTTPBadGateway() from None

        if scope() != initial:
            raise web.HTTPConflict()
        return web.json_response(
            {
                "actions": list(actions.values()),
                "ticket": self.issue(initial, signature),
            }
        )
