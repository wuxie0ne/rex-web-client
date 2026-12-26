"""Direct access to a disposable execution host over its private Unix socket."""

from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp


class HostError(RuntimeError):
    def __init__(self, status, error):
        self.status = status
        self.error = error
        super().__init__(error)


class HostClient:
    def __init__(self, socket, token_file=None):
        self.socket = socket
        self.token_file = token_file

    def connection(self):
        headers = {"Accept-Encoding": "identity"}
        if self.token_file:
            headers["Authorization"] = (
                "Bearer " + Path(self.token_file).read_text().strip()
            )
        return aiohttp.ClientSession(
            "http://localhost",
            connector=aiohttp.UnixConnector(path=self.socket),
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=30),
        )

    async def request(self, path, /, body=None, **query):
        async with (
            self.connection() as client,
            client.request(
                "GET" if body is None else "POST",
                "/v1/" + path,
                json=body,
                params=query,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(
                    total={"review-checks": 100, "worktree": 70}.get(path, 30)
                ),
            ) as response,
        ):
            if response.status == 401:
                raise HostError(401, "unauthorized")
            data = await response.json()
            if response.status != 200:
                raise HostError(response.status, data.get("error"))
            return data

    @asynccontextmanager
    async def stream(self, path):
        async with (
            self.connection() as client,
            client.ws_connect("/v1/" + path, max_msg_size=17 << 20) as ws,
        ):
            yield ws
