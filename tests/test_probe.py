"""Exercise both public entry points against the same private gateway."""

import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import WSServerHandshakeError

from tests.ade_fixture import studio_config
from tests.gateway import login_code
from tests.web_client import signed_in_client


class Boundaries(unittest.IsolatedAsyncioTestCase):
    async def test_standalone_https_and_loopback_logins(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        remote = {"Host": "studio.test:9443", "Origin": "https://studio.test:9443"}
        config = {
            **studio_config(root / "unused.sock"),
            "origin": "https://daily.test",
            "ade_web_origin": remote["Origin"] + "/",
        }
        client, local = await signed_in_client(self, root, config)
        port = urlsplit(local["Origin"]).port
        local_name = f"rwp-{port}"
        for host in (
            "studio.test",
            "studio.test:8443",
            "daily.test",
            "other.test:9443",
        ):
            headers = {"Host": host, "X-Forwarded-Host": remote["Host"]}
            self.assertEqual((await client.get("/", headers=headers)).status, 403)
        for site, other, name, secure in (
            (local, remote, local_name, False),
            (remote, local, "__Host-rwp-9443", True),
        ):
            self.assertEqual((await client.get("/", headers=site)).status, 200)
            code = await login_code()
            mixed = {"Origin": other["Origin"]}
            denied = await client.post(
                "/api/login", headers={**site, **mixed}, data=code
            )
            self.assertEqual(denied.status, 403)
            res = await client.post("/api/login", headers=site, data=code)
            self.assertEqual(res.status, 200)
            cookie = res.cookies[name]
            self.assertEqual(bool(cookie["secure"]), secure)
            self.assertTrue(cookie["httponly"])
            self.assertEqual(cookie["samesite"], "Strict")
            self.assertEqual(cookie["path"], "/")
            site["Cookie"] = f"{name}={cookie.value}"
            self.assertEqual((await client.get("/api/auth", headers=site)).status, 204)
            route = "/api/sync/workspaces/events"
            with self.assertRaises(WSServerHandshakeError) as denied:
                await client.ws_connect(route, headers={**site, **mixed})
            self.assertEqual(denied.exception.status, 403)
            async with client.ws_connect(route, headers=site) as ws:
                self.assertEqual(await ws.receive_json(timeout=2), 0)

        # Even a renamed cookie must stay bound to its original entry point.
        copied = local["Cookie"].replace(local_name, "__Host-rwp-9443")
        res = await client.get("/api/auth", headers={**remote, "Cookie": copied})
        self.assertEqual(res.status, 401)
        res = await client.post("/api/logout", headers=remote)
        self.assertEqual(res.status, 204)
        self.assertEqual(res.cookies["__Host-rwp-9443"]["max-age"], "0")
        self.assertEqual((await client.get("/api/auth", headers=remote)).status, 401)
        self.assertEqual((await client.get("/api/auth", headers=local)).status, 204)
