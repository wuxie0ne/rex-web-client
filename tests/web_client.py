"""Authenticated HTTP fixture for unittest cases with their own host registry."""

import time
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

import server


async def signed_in_client(case, registry):
    case.enterContext(patch("builtins.print"))
    client = await case.enterAsyncContext(
        TestClient(TestServer(server.make_app(registry=registry)))
    )
    logins = client.server.app[server.LOGINS]
    logins.sessions["ok"] = time.monotonic() + 120
    headers = {
        "Host": server.urlsplit(logins.origin).netloc,
        "Origin": logins.origin,
        "Cookie": logins.cookie + "=ok",
    }
    return client, headers
