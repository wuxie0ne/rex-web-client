"""The Web gateway's only route to an independent ADE host."""

import asyncio
import json
import os
import tempfile
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import aiohttp

from ade.settings import read_token
from ade.tailnet import PeerResolver
from https_endpoint import HttpsEndpoint, reject_redirect


class CredentialsRejected(aiohttp.ClientError):
    """The host rejected this gateway. The browser login is independent."""

    close_code = 4403


class IncompatibleHost(aiohttp.ClientError):
    """Fail closed before forwarding operations to a missing or different host."""


class HostIdentity:
    """One authenticated handshake per active registration, shared by all panes."""

    def __init__(self, path=None):
        self.path = path
        self.host_id = None
        self.lock = asyncio.Lock()
        self.info = None

    async def verify(self, client, refresh=False):
        if not self.info or refresh:
            async with self.lock:
                if not self.info or refresh:
                    self.info = None
                    async with client.get(
                        "/v1/info", allow_redirects=False
                    ) as response:
                        if response.status == 401:
                            raise CredentialsRejected()
                        if (
                            response.status != 200
                            or response.content_type != "application/json"
                        ):
                            raise IncompatibleHost()
                        body = bytearray()
                        async for part in response.content.iter_chunked(4096):
                            if len(body) + len(part) > 16384:
                                raise IncompatibleHost()
                            body.extend(part)
                    try:
                        data = json.loads(body)
                        if (
                            not isinstance(data, dict)
                            or data.get("protocol_version") != 2
                            or not all(
                                isinstance(data.get(k), str) and data[k]
                                for k in ("server_version", "arch")
                            )
                            or not isinstance(data.get("capabilities"), list)
                            or not {
                                "local_input",
                                "snapshot",
                                "files",
                                "git",
                                "acp",
                                "review_checks",
                            }.issubset(data["capabilities"])
                        ):
                            raise IncompatibleHost()
                        current = str(uuid.UUID(data["host_id"]))
                        uuid.UUID(data["instance_id"])
                    except (TypeError, ValueError, KeyError, AttributeError):
                        raise IncompatibleHost() from None
                    if self.host_id and self.host_id != current:
                        raise IncompatibleHost()
                    if self.path:
                        self.pin(current)
                    self.host_id = current
                    self.info = data
        client.headers["X-ADE-Host"] = self.host_id

    def pin(self, current):
        path = self.path
        if not path.exists():
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Publish a complete binding without replacing a concurrent winner.
            with tempfile.NamedTemporaryFile(dir=path.parent) as f:
                f.write(current.encode())
                f.flush()
                try:
                    os.link(f.name, path)
                except FileExistsError:
                    pass
        if path.read_bytes().strip() != current.encode():
            raise IncompatibleHost()


def _connector(socket):
    return (
        aiohttp.UnixConnector(path=socket)
        if socket
        else aiohttp.TCPConnector(resolver=PeerResolver())
    )


class _Pool:
    """Own transports for one active registration, never its credentials."""

    def __init__(self, socket):
        self.connector = _connector(socket)
        self.key = None

    async def acquire(self, socket, identity):
        if self.connector.closed:
            raise aiohttp.ClientConnectionError("ADE host disconnected")
        if socket:
            # A new listener can take over this address while a gateway is
            # running. Never send a fresh command through the retired socket.
            stat = socket.stat()
            key = stat.st_dev, stat.st_ino, stat.st_ctime_ns
            if self.key is None:
                self.key = key
            elif key != self.key:
                previous = self.connector
                self.connector = _connector(socket)
                self.key = key
                if identity:
                    identity.info = None
                await previous.close()
        return self.connector


@dataclass(frozen=True)
class Endpoint:
    """Never serialize connection details into the public machine registry."""

    origin: str
    socket: Path | None
    token_file: str | None
    _pool: _Pool | None = field(default=None, compare=False, repr=False)

    identity: HostIdentity | None = field(default=None, compare=False, repr=False)

    def bind(self, path=None):
        return replace(self, identity=HostIdentity(path))

    def pooled(self):
        return replace(self, _pool=_Pool(self.socket))

    @property
    def connector(self):
        return self._pool.connector if self._pool else None

    async def close(self):
        if self.connector is not None:
            await self.connector.close()

    @classmethod
    def from_config(cls, row):
        if (
            not isinstance(row, dict)
            or row.keys() - {"label", "socket", "url", "token_file"}
            or ("socket" in row) == ("url" in row)
        ):
            raise ValueError("Select one ADE socket or HTTPS origin")
        key = row.get("token_file")
        if "socket" in row:
            path = Path(row["socket"]).expanduser()
            if not path.is_absolute():
                raise ValueError("Use an absolute ADE socket path")
            return cls("http://localhost", path, key)
        if not key:
            raise ValueError("Remote ADE hosts require a token_file")
        return cls(HttpsEndpoint(row["url"]).origin, None, key)

    @asynccontextmanager
    async def connection(self, *, refresh=False):
        trace = aiohttp.TraceConfig()
        trace.on_request_redirect.append(reject_redirect)
        connector = (
            await self._pool.acquire(self.socket, self.identity) if self._pool else None
        )
        token = read_token(self.token_file)
        headers = {"Authorization": token} if token else {}
        if self.socket:
            headers["Accept-Encoding"] = "identity"
        async with aiohttp.ClientSession(
            base_url=self.origin,
            connector=connector or _connector(self.socket),
            connector_owner=connector is None,
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(total=30, sock_connect=5),
            headers=headers,
            trace_configs=[trace],
        ) as client:
            if self.identity:
                await self.identity.verify(client, refresh)
            yield client

    async def request(self, path, /, body=None, **query):
        async with (
            self.connection() as client,
            client.request(
                "GET" if body is None else "POST",
                "/v1/" + path,
                json=body,
                params=query,
                timeout=aiohttp.ClientTimeout(
                    total={"review-checks": 100, "worktree": 70}.get(path, 30),
                    sock_connect=5,
                ),
                allow_redirects=False,
            ) as response,
        ):
            # Authentication runs before the host's JSON error handler.
            if response.status == 401:
                raise CredentialsRejected()
            data = await response.json()
            if response.status != 200:
                raise HostError(response.status, data.get("error"))
            return data

    @asynccontextmanager
    async def stream(self, path, *, compress=False):
        try:
            async with (
                self.connection(refresh=path == "terminals/events") as client,
                client.ws_connect(
                    "/v1/" + path,
                    heartbeat=20,
                    max_msg_size=17 << 20,
                    compress=15 if compress and not self.socket else 0,
                ) as ws,
            ):
                yield ws
        except aiohttp.WSServerHandshakeError as exc:
            if exc.status == 401:
                raise CredentialsRejected() from None
            raise


class HostError(RuntimeError):
    def __init__(self, status, error):
        self.status = status
        self.error = error
        super().__init__(error)
