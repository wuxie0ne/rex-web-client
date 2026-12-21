"""Authenticated HTTP fixture for unittest cases with their own host registry."""

import time
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

import server


async def signed_in_client(case, registry):
    case.enterContext(
        patch.multiple(
            server, sessions={"ok": time.monotonic() + 120}, codes={}, streams={}
        )
    )
    case.enterContext(patch("builtins.print"))
    client = await case.enterAsyncContext(
        TestClient(TestServer(server.make_app([], registry=registry)))
    )
    headers = {
        "Host": server.urlsplit(server.origin).netloc,
        "Origin": server.origin,
        "Cookie": server.cookie + "=ok",
    }
    return client, headers
