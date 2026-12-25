"""The Web gateway's only route to an independent ADE host."""

from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import aiohttp

from ade.settings import read_token
from https_endpoint import HttpsEndpoint, reject_redirect


class CredentialsRejected(aiohttp.ClientError):
    """The host rejected this gateway. The browser login is independent."""

    close_code = 4403


@dataclass(frozen=True)
class Endpoint:
    """Never serialize connection details into the public machine registry."""

    origin: str
    socket: Path | None
    token_file: str | None
    connector: aiohttp.BaseConnector | None = field(
        default=None, compare=False, repr=False
    )

    def pooled(self):
        return replace(self, connector=aiohttp.TCPConnector())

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
    async def connection(self):
        trace = aiohttp.TraceConfig()
        trace.on_request_redirect.append(reject_redirect)
        # Reuse the HTTPS transport, never a previous request's credentials.
        connector = self.connector
        if connector is not None and connector.closed:
            raise aiohttp.ClientConnectionError("ADE host disconnected")
        token = read_token(self.token_file)
        headers = {"Authorization": token} if token else {}
        if self.socket:
            headers["Accept-Encoding"] = "identity"
        async with aiohttp.ClientSession(
            base_url=self.origin,
            connector=connector
            or (
                aiohttp.UnixConnector(path=self.socket)
                if self.socket
                else aiohttp.TCPConnector()
            ),
            connector_owner=connector is None,
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(total=30, sock_connect=5),
            headers=headers,
            trace_configs=[trace],
        ) as client:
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
                self.connection() as client,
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
