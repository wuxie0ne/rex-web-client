"""Exercise both public entry points against the same private gateway."""

import tempfile
import unittest
from pathlib import Path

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
        for host in (
            "studio.test",
            "studio.test:8443",
            "daily.test",
            "other.test:9443",
        ):
            headers = {"Host": host, "X-Forwarded-Host": remote["Host"]}
            self.assertEqual((await client.get("/", headers=headers)).status, 403)
        # Cookie attributes and cross-site replay are covered by TestAuthSitesAndBroker.
        # Check that the actual listener routes both sites and upgrades their streams.
        async with client.post(
            "/api/login", headers=remote, data=await login_code()
        ) as res:
            self.assertEqual(res.status, 200)
            remote["Cookie"] = res.headers["Set-Cookie"].split(";", 1)[0]
        for site, other in ((local, remote), (remote, local)):
            self.assertEqual((await client.get("/", headers=site)).status, 200)
            mixed = {"Origin": other["Origin"]}
            route = "/api/sync/workspaces/events"
            with self.assertRaises(WSServerHandshakeError) as denied:
                await client.ws_connect(route, headers={**site, **mixed})
            self.assertEqual(denied.exception.status, 403)
            async with client.ws_connect(route, headers=site) as ws:
                self.assertEqual(await ws.receive_json(timeout=2), 0)

        res = await client.post("/api/logout", headers=remote)
        self.assertEqual(res.status, 204)
        self.assertEqual((await client.get("/api/auth", headers=remote)).status, 401)
        self.assertEqual((await client.get("/api/auth", headers=local)).status, 204)
