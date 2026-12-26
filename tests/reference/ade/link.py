"""Gateway side of one-use pairing. No credentials enter the browser registry."""

import asyncio
import json
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
from aiohttp import web

from . import tailnet
from .endpoint import Endpoint, HostError, IncompatibleHost


async def resolve(value, targets):
    if not isinstance(value, str):
        raise TypeError
    value = value.strip().lower().removesuffix("/")
    if value.startswith("https://"):
        return tailnet.origin(value)
    if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", value) and targets is None:
        try:
            return await asyncio.to_thread(tailnet.resolve, value)
        except RuntimeError:
            raise web.HTTPFailedDependency(text="portico.peers_unavailable") from None
    if value.endswith(".ts.net"):
        return tailnet.origin(f"https://{value}:{tailnet.PORT}")
    raise ValueError


# A reverse proxy can replace a 502 from the gateway with its own HTML.
# A failed pairing dependency is an application error on a reachable gateway.
async def check_target(url, targets):
    if targets is not None:
        # Pairing canonicalizes the default HTTPS port. Allow operators to
        # write it explicitly in either a literal rule or a hostname pattern.
        if url not in targets and url + ":443" not in targets:
            raise web.HTTPForbidden(text="portico.pair_target_denied")
        return
    try:
        trusted = await asyncio.to_thread(tailnet.is_peer, url)
    except RuntimeError:
        raise web.HTTPFailedDependency(text="portico.peers_unavailable") from None
    if not trusted:
        raise web.HTTPForbidden(text="portico.pair_port_denied")


async def exchange(client, data=None):
    async with client.request(
        "GET" if data is None else "POST",
        "/v1/pair",
        json=data,
        allow_redirects=False,
    ) as response:
        if response.status in (401, 410):
            raise web.HTTPBadRequest(text="portico.invalid_pair_code")
        if response.status != 200 or response.content_type != "application/json":
            raise ValueError("Not an ADE pairing endpoint")
        body = bytearray()
        async for chunk in response.content.iter_chunked(1024):
            if len(body) + len(chunk) > 2048:
                raise ValueError("Unexpected pairing response")
            body.extend(chunk)
        return json.loads(body)


async def revoke(endpoint):
    try:
        async with asyncio.timeout(3):
            return await endpoint.request("unpair", {}) == {"revoked": True}
    except (OSError, ValueError, aiohttp.ClientError, HostError):
        return False


def forget(endpoint):
    Path(endpoint.token_file).unlink(missing_ok=True)


def stage_token(path):
    path.parent.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(token)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return token


@asynccontextmanager
async def connect(endpoint, code, authorized):
    """Publish the registry entry only after the private API and WSS both work."""
    path = Path(endpoint.token_file)
    url = endpoint.origin
    stored = committed = False
    binding = endpoint.identity.path if endpoint.identity else None
    fresh = binding and not binding.exists()
    try:
        async with asyncio.timeout(20):
            async with Endpoint(url, None, None).connection() as client:
                invitation = await exchange(client)
                if invitation != {"service": "ade", "ticket": code[:4], "origin": url}:
                    raise web.HTTPBadRequest(text="portico.pair_target_mismatch")
                if not authorized():
                    raise web.HTTPUnauthorized()
                # Stage a fresh per-gateway token before the one-use operation.
                # A different host or a failed pairing can never reuse this key.
                token = stage_token(path)
                stored = True
                if await exchange(
                    client, {"origin": url, "code": code, "token": token}
                ) != {"paired": True}:
                    raise ValueError("Unexpected pairing response")
            async with endpoint.stream("terminals/events") as ws:
                snapshot = await ws.receive_json()
                if (
                    not isinstance(snapshot, dict)
                    or not isinstance(snapshot.get("terminals"), list)
                    or not snapshot.get("version")
                ):
                    raise ValueError("Invalid ADE event stream")
    except IncompatibleHost:
        raise web.HTTPFailedDependency(text="portico.host_incompatible") from None
    except (aiohttp.ClientError, HostError, ValueError, OSError, TypeError) as exc:
        if stored:
            raise web.HTTPFailedDependency(text="portico.pair_incomplete") from exc
        if isinstance(exc, aiohttp.ClientConnectorDNSError):
            raise web.HTTPFailedDependency(text="portico.dns_failed") from exc
        if isinstance(exc, OSError) and not isinstance(
            exc, (aiohttp.ClientError, TimeoutError, ConnectionError)
        ):
            raise
        raise web.HTTPFailedDependency(text="portico.host_unverified") from exc
    else:
        yield
        committed = True
    finally:
        if stored and not committed:
            try:
                await revoke(Endpoint(url, None, str(path)))
            finally:
                forget(endpoint)
                if fresh and endpoint.identity.host_id:
                    binding.unlink(missing_ok=True)
