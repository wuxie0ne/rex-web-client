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
            raise web.HTTPFailedDependency(
                text="无法读取网关的 Tailscale 设备列表，请检查 Tailscale 或配置 ade_pair_targets"
            ) from None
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
            raise web.HTTPForbidden(text="此地址不在 ADE 配对允许名单中")
        return
    try:
        trusted = await asyncio.to_thread(tailnet.is_peer, url)
    except RuntimeError:
        raise web.HTTPFailedDependency(
            text="无法读取网关的 Tailscale 设备列表，请检查 Tailscale 或配置 ade_pair_targets"
        ) from None
    if not trusted:
        raise web.HTTPForbidden(
            text="请使用已知 Tailscale 设备的 8443 端口，或配置 ade_pair_targets"
        )


async def exchange(client, data=None):
    async with client.request(
        "GET" if data is None else "POST",
        "/v1/pair",
        json=data,
        allow_redirects=False,
    ) as response:
        if response.status in (401, 410):
            raise web.HTTPBadRequest(text="配对码无效或已过期，请在远端重新生成")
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
                    raise web.HTTPBadRequest(text="地址和配对码不匹配，请核对远端输出")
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
        raise web.HTTPFailedDependency(
            text="主机身份或协议不匹配，请检查地址和 ADE Server 版本"
        ) from None
    except (aiohttp.ClientError, HostError, ValueError, OSError, TypeError) as exc:
        if stored:
            raise web.HTTPFailedDependency(
                text="配对未完成，请检查远端服务和 WebSocket 代理，重新生成配对码"
            ) from exc
        if isinstance(exc, aiohttp.ClientConnectorDNSError):
            raise web.HTTPFailedDependency(
                text="网关无法解析主机名，请检查 DNS 和 Tailscale 设备列表"
            ) from exc
        if isinstance(exc, OSError) and not isinstance(
            exc, (aiohttp.ClientError, TimeoutError, ConnectionError)
        ):
            raise
        raise web.HTTPFailedDependency(
            text="无法验证 ADE 主机，请检查 HTTPS 地址、证书和远端服务"
        ) from exc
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
