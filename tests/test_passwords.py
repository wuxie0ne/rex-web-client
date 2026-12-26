import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

import server
from machines import Machines
from passwords import PASSWORD

FIRST = "  this is a long passphrase  "
SECOND = "第二个密码 containing more than fifteen characters"


class Passwords(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.registry = Machines({}, self.root / "machines.json")
        self.origin = "https://workspace.test"
        self.enterContext(
            patch.multiple(
                server,
                origin=self.origin,
                secure=True,
                cookie="__Host-rwp",
                sessions={},
                idle_locks={},
                codes={},
                streams={},
            )
        )
        self.enterContext(patch("builtins.print"))
        self.app = server.make_app([], registry=self.registry)
        self.client = await self.enterAsyncContext(TestClient(TestServer(self.app)))
        self.headers = {"Host": "workspace.test", "Origin": self.origin}
        self.store = self.app[PASSWORD]
        self.code = next(iter(server.codes))
        self.auth = await self.sign_in(self.code)

    async def login(self, secret):
        return await self.client.post("/api/login", data=secret, headers=self.headers)

    async def sign_in(self, secret):
        res = await self.login(secret)
        self.assertEqual(res.status, 200)
        return {
            **self.headers,
            "Cookie": server.cookie + "=" + res.cookies[server.cookie].value,
        }

    async def change(self, password=FIRST, current="", headers=None):
        return (
            await self.client.post(
                "/api/password",
                json={"password": password, "current": current},
                headers=headers or self.auth,
            )
        ).status

    async def test_second_https_port_keeps_the_first_login(self):
        origin = "https://workspace.test:8443"
        secure, cookie = server.login_cookie(origin)
        self.assertTrue(secure)
        self.assertTrue(cookie.startswith("__Host-"))
        self.assertNotEqual(cookie, server.cookie)
        self.assertNotEqual(
            cookie, server.login_cookie("https://workspace.test:8444")[1]
        )
        headers = {"Host": "workspace.test:8443", "Origin": origin}
        client = self.client
        with patch.multiple(server, origin=origin, secure=secure, cookie=cookie):
            self.assertEqual((await client.get("/", headers=headers)).status, 200)
            self.assertEqual((await client.get("/", headers=self.headers)).status, 403)
            # A browser sends the first instance's cookie to this port too.
            headers["Cookie"] = self.auth["Cookie"]
            self.assertEqual(
                (await client.get("/api/auth", headers=headers)).status, 401
            )
            code = next(iter(server.codes))
            denied = await client.post(
                "/api/login", headers={**headers, "Origin": self.origin}, data=code
            )
            self.assertEqual(denied.status, 403)
            res = await client.post("/api/login", headers=headers, data=code)
            self.assertEqual(res.status, 200)
            self.assertTrue(res.cookies[cookie]["secure"])
            headers["Cookie"] += f"; {cookie}={res.cookies[cookie].value}"
            self.assertEqual(
                (await client.get("/api/auth", headers=headers)).status, 204
            )
            logged_out = await client.post("/api/logout", headers=headers)
            self.assertEqual(set(logged_out.cookies), {cookie})
            self.assertEqual(logged_out.cookies[cookie]["max-age"], "0")
        self.assertEqual((await client.get("/api/auth", headers=self.auth)).status, 204)

    async def test_password_lifecycle(self):
        self.assertEqual((await self.login(self.code)).status, 403)
        self.assertEqual(await self.change(headers=self.headers), 401)
        self.assertEqual(
            await self.change(headers={**self.auth, "Origin": "https://other.test"}),
            403,
        )
        self.assertEqual(
            (await self.client.get("/api/password", headers=self.headers)).status, 401
        )
        for bad in ("x" * 14, " " * 18, "x" * 129, [], None):
            self.assertEqual(await self.change(bad), 400)
        self.assertFalse(self.store.path.exists())
        self.assertEqual(await self.change(), 204)
        self.assertFalse(server.codes)
        self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(FIRST, self.store.path.read_text())
        self.assertEqual(
            await (await self.client.get("/api/password", headers=self.auth)).json(),
            {"configured": True},
        )
        self.assertEqual((await self.login(FIRST.strip())).status, 403)
        other = await self.sign_in(FIRST)
        key = other["Cookie"].split("=", 1)[1]
        held = asyncio.create_task(asyncio.sleep(60))
        server.streams[key] = {held}
        self.assertEqual(await self.change(SECOND), 403)
        self.assertEqual(await self.change(SECOND, FIRST), 204)
        await asyncio.sleep(0)
        self.assertTrue(held.cancelled())
        self.assertEqual(
            (await self.client.get("/api/auth", headers=other)).status, 401
        )
        self.assertEqual(
            (await self.client.get("/api/auth", headers=self.auth)).status, 204
        )
        self.assertEqual((await self.login(FIRST)).status, 403)
        await self.sign_in(SECOND)
        # A fresh application uses the same verifier without persisting login cookies.
        fresh = server.make_app([], registry=self.registry)[PASSWORD]
        await fresh.verify(SECOND)

    async def test_throttle_and_recovery(self):
        self.assertEqual(await self.change(), 204)
        for _ in range(5):
            self.assertEqual((await self.login("wrong")).status, 403)
        self.assertEqual((await self.login(FIRST)).status, 429)
        self.assertEqual(await self.change(SECOND, FIRST), 429)
        server.codes.update(
            {"access": time.monotonic() + 30, "recover": time.monotonic() + 30}
        )
        await self.sign_in("access")
        self.assertEqual(await self.change(SECOND, "recover"), 204)
        self.assertEqual((await self.login("recover")).status, 403)
        await self.sign_in(SECOND)

    async def test_failure_and_revocation(self):
        self.assertEqual(await self.change(), 204)
        original = self.store.path.read_bytes()
        with patch("state_file.os.replace", side_effect=OSError):
            self.assertEqual(await self.change(SECOND, FIRST), 500)
        self.assertEqual(self.store.path.read_bytes(), original)
        async with self.store.lock:
            self.assertEqual((await self.login(FIRST)).status, 429)
        server.codes["reset"] = time.monotonic() + 30
        with patch(
            "server.asyncio.to_thread",
            side_effect=lambda *args: server.sessions.clear(),
        ):
            self.assertEqual(await self.change(SECOND, "reset"), 401)
        self.assertEqual(self.store.path.read_bytes(), original)

    async def test_idle_deadline(self):
        key = self.auth["Cookie"].split("=", 1)[1]
        idle = server.idle_locks[key]
        deadline = idle.timer.when()
        self.assertEqual(idle.minutes, 60)
        self.assertLess(deadline, server.sessions[key])
        other = await self.sign_in(next(iter(server.codes)))

        async def update(**data):
            res = await self.client.post(
                "/api/idle", headers=self.auth, json={"login": idle.tag, **data}
            )
            return res.status

        self.assertEqual(
            (await self.client.get("/api/auth", headers=self.auth)).status, 204
        )
        self.assertEqual(await update(minutes=-1), 400)
        self.assertEqual(await update(minutes=True), 400)
        self.assertEqual(await update(login="stale", lock=True), 409)
        self.assertEqual(idle.timer.when(), deadline)
        self.assertEqual(await update(minutes=0), 204)
        self.assertEqual(idle.timer.when(), server.sessions[key])
        self.assertEqual(await update(minutes=1), 204)
        self.assertLess(idle.timer.when(), deadline)
        self.assertEqual(await update(), 204)
        self.assertEqual(idle.minutes, 1)
        # Expire with an open stream, without waiting a minute or sending
        # another HTTP request to cause lazy expiration.
        held = asyncio.create_task(asyncio.sleep(30))
        server.streams[key] = {held}
        idle.last -= 61
        idle.update(1, 61)
        await asyncio.wait({held}, timeout=1)
        self.assertTrue(held.cancelled())
        self.assertNotIn(key, server.sessions)
        self.assertNotIn(key, server.idle_locks)
        self.assertEqual(await update(), 401)
        self.assertEqual(
            (await self.client.get("/api/auth", headers=other)).status, 204
        )
