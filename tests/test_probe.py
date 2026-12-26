import asyncio
import json
import os
import runpy
import tempfile
import time
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from aiohttp import WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer

import server
import terminal_routes


class Boundaries(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_gateway_explains_how_to_restart(self):
        login = server.local_login
        with patch.object(login, "ADDRESS", f"\0ade-test-{os.getpid()}"):
            async with await login.listen({}):
                with self.assertRaisesRegex(login.LoginSocketBusy, "existing gateway"):
                    await login.listen({})
            async with await login.listen({}):
                pass

    def test_standalone_profile_has_own_origin_state_and_login(self):
        script = Path(server.__file__).resolve()
        with (
            tempfile.TemporaryDirectory() as root,
            chdir(root),
            patch.dict(os.environ, HOME=root, REX_WEB_STATE_DIR=root + "/daily"),
            patch.object(server.local_login, "ADDRESS", "\0daily"),
            patch("sys.argv", ["server.py", "--service"]),
            patch("builtins.print"),
            patch.object(web, "run_app") as listen,
        ):
            daily = {
                "origin": "https://daily.test",
                "port": 17832,
                "https_targets": ["https://other.test"],
            }
            Path("config.json").write_text(json.dumps(daily))
            profile = runpy.run_path(str(script), run_name="__main__")
            registry = listen.call_args.args[0][server.REGISTRY]
            base = Path(root) / ".local/state/rex-web-ade"
            self.assertEqual(registry.state, base / "standalone/machines.json")
            self.assertEqual(registry.ade["studio"].socket, base / "host/host.sock")
            self.assertEqual(list(registry.rows), ["studio"])
            self.assertNotIn("httpsTargets", registry.view())
            self.assertEqual(profile["origin"], "http://127.0.0.1:17835")
            self.assertEqual(
                listen.call_args.args[0][server.LOGINS].cookie, "rwp-17835"
            )
            self.assertNotIn(profile["ADE_WEB_ORIGIN"], listen.call_args.args[0])
            self.assertEqual(listen.call_args.kwargs["host"], "127.0.0.1")
            self.assertEqual(listen.call_args.kwargs["port"], 17835)

    def test_ade_web_port_override_and_validation(self):
        self.assertEqual(server.ade_web_port(8084), 8084)
        for value in (None, True, False, 0, -1, 65536, "8084", 8084.0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                server.ade_web_port(value)
        script = Path(server.__file__).resolve()
        with (
            tempfile.TemporaryDirectory() as root,
            chdir(root),
            patch.dict(os.environ, HOME=root),
            patch.object(server.local_login, "ADDRESS", "\0daily"),
            patch("sys.argv", ["server.py", "--service"]),
            patch("builtins.print"),
            patch.object(web, "run_app") as listen,
        ):
            settings = {
                "origin": "https://daily.test",
                "port": 17832,
                "ade_web_origin": "https://cp.example.test",
            }
            for port, expected in (
                (8084, "http://127.0.0.1:8084"),
                (80, "http://127.0.0.1"),
            ):
                with self.subTest(port=port):
                    settings["ade_web_port"] = port
                    Path("config.json").write_text(json.dumps(settings))
                    profile = runpy.run_path(str(script), run_name="__main__")
                    app = listen.call_args.args[0]
                    self.assertEqual(profile["origin"], expected)
                    self.assertEqual(
                        listen.call_args.args[0][server.LOGINS].cookie,
                        "rwp" if port == 80 else f"rwp-{port}",
                    )
                    self.assertEqual(listen.call_args.kwargs["port"], port)
                    self.assertEqual(
                        app[profile["ADE_WEB_ORIGIN"]], "https://cp.example.test"
                    )

    def test_ade_web_origin_requires_one_https_site(self):
        self.assertEqual(
            server.ade_web_origin("https://studio.test:443/"), "https://studio.test"
        )
        for value in (
            None,
            "",
            "http://studio.test",
            "https://*.test",
            "https://studio.test:65536",
            "https://user@studio.test",
            "https://studio.test/path",
            "https://studio.test/?port=9443",
        ):
            with self.subTest(value=value), self.assertRaises((TypeError, ValueError)):
                server.ade_web_origin(value)

    async def test_standalone_https_and_loopback_logins(self):
        script = Path(server.__file__).resolve()
        remote = {"Host": "studio.test:9443", "Origin": "https://studio.test:9443"}
        local = {"Host": "127.0.0.1:17835", "Origin": "http://127.0.0.1:17835"}
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("builtins.print"))
        with (
            chdir(root),
            patch.dict(os.environ, HOME=root),
            patch.object(server.local_login, "ADDRESS", "\0test"),
            patch("sys.argv", ["server.py"]),
            patch.object(web, "run_app") as listen,
        ):
            settings = {
                "origin": "https://daily.test",
                "port": 17832,
                "ade_web_origin": remote["Origin"] + "/",
            }
            Path("config.json").write_text(json.dumps(settings))
            runpy.run_path(str(script), run_name="__main__")
        app = listen.call_args.args[0]
        client = await self.enterAsyncContext(TestClient(TestServer(app)))
        for host in (
            "studio.test",
            "studio.test:8443",
            "daily.test",
            "other.test:9443",
        ):
            headers = {"Host": host, "X-Forwarded-Host": remote["Host"]}
            self.assertEqual((await client.get("/", headers=headers)).status, 403)
        for site, other, name, secure in (
            (local, remote, "rwp-17835", False),
            (remote, local, "__Host-rwp-9443", True),
        ):
            self.assertEqual((await client.get("/", headers=site)).status, 200)
            code = next(iter(app[server.LOGINS].codes))
            mixed = {**site, "Origin": other["Origin"]}
            denied = await client.post("/api/login", headers=mixed, data=code)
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
        copied = local["Cookie"].replace("rwp-17835", "__Host-rwp-9443")
        res = await client.get("/api/auth", headers={**remote, "Cookie": copied})
        self.assertEqual(res.status, 401)
        res = await client.post("/api/logout", headers=remote)
        self.assertEqual(res.status, 204)
        self.assertEqual(res.cookies["__Host-rwp-9443"]["max-age"], "0")
        self.assertEqual((await client.get("/api/auth", headers=remote)).status, 401)
        self.assertEqual((await client.get("/api/auth", headers=local)).status, 204)

    async def test_service_login(self):
        headers = {"Host": "localhost:8080", "Origin": "http://localhost:8080"}
        address = "\0rex-web-test-" + server.secrets.token_hex(10)
        self.enterContext(patch.object(server.local_login, "ADDRESS", address))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = server.make_app(
            service=True,
            registry=server.Machines({}, root / "machines.json"),
            origin=headers["Origin"],
        )
        logins = app[server.LOGINS]
        async with TestClient(TestServer(app)) as c:
            self.assertFalse(logins.codes)
            for expired in (True, False):
                reader, writer = await asyncio.open_unix_connection(address)
                code = (await reader.readline()).decode().strip()
                writer.close()
                await writer.wait_closed()
                self.assertIn(code, logins.codes)
                if expired:
                    logins.codes[code] = time.monotonic() - 1
                for expected in (403 if expired else 200, 403):
                    response = await c.post("/api/login", headers=headers, data=code)
                    self.assertEqual(response.status, expected)

    async def test_auth(self):
        async def allowed(request):
            return web.Response(status=204)

        app = web.Application(middlewares=[server.guard])
        logins = app[server.LOGINS] = server.BrowserSessions("http://localhost:8080")
        app.router.add_post("/api/login", server.login)
        app.router.add_get("/api/C/terminal", allowed)
        async with TestClient(TestServer(app)) as c:
            headers = {"Host": "localhost:8080", "Origin": "http://localhost:8080"}
            with (
                patch.object(logins, "codes", {"code": float("inf")}),
                patch.object(logins, "sessions", {}),
            ):
                route = "/api/C/terminal"
                self.assertEqual((await c.get(route, headers=headers)).status, 401)
                res = await c.post("/api/login", headers=headers, data="code")
                self.assertEqual(res.status, 200)
                self.assertEqual(
                    (await c.post("/api/login", headers=headers, data="code")).status,
                    403,
                )
                key = res.cookies[logins.cookie].value
                headers["Cookie"] = logins.cookie + "=" + key
                self.assertEqual((await c.get(route, headers=headers)).status, 204)
                for name in ["Origin", "Host"]:
                    self.assertEqual(
                        (
                            await c.get(
                                route, headers={**headers, name: "evil.invalid"}
                            )
                        ).status,
                        403,
                    )
                logins.sessions[key] = time.monotonic() - 1
                self.assertEqual((await c.get(route, headers=headers)).status, 401)

    async def test_logout_is_scoped_to_one_login(self):
        async def hold(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            try:
                await ws.receive()
            finally:
                await ws.close()
            return ws

        app = web.Application(middlewares=[server.guard])
        logins = app[server.LOGINS] = server.BrowserSessions("http://localhost:8080")
        app.router.add_get("/api/auth", server.auth)
        app.router.add_post("/api/logout", server.logout)
        app.router.add_get("/api/local/terminal", hold)
        app.router.add_get("/api/local/files/write", hold)
        expires = time.monotonic() + 60
        async with TestClient(TestServer(app)) as c:
            url = str(c.make_url("/")).rstrip("/")
            with (
                patch.object(logins, "origin", url),
                patch.object(logins, "sessions", {"one": expires, "two": expires}),
            ):
                headers = {"Origin": url, "Cookie": logins.cookie + "=one"}
                other = {**headers, "Cookie": logins.cookie + "=two"}
                sockets = [
                    await c.ws_connect("/api/local/" + path, headers=headers)
                    for path in ("terminal", "files/write")
                ]
                second = await c.ws_connect("/api/local/terminal", headers=other)
                res = await c.post(
                    "/api/logout", headers={**headers, "Origin": "https://invalid.test"}
                )
                self.assertEqual(res.status, 403)
                res = await c.post("/api/logout", headers=headers)
                self.assertEqual(res.status, 204)
                self.assertEqual(res.cookies[logins.cookie]["max-age"], "0")
                self.assertEqual(
                    (await c.get("/api/auth", headers=headers)).status, 401
                )
                self.assertEqual((await c.get("/api/auth", headers=other)).status, 204)
                async with asyncio.timeout(3):
                    for ws in sockets:
                        await ws.receive()
                        self.assertTrue(ws.closed)
                self.assertIn("two", logins.streams)
                await second.close()

    async def test_stream_failure_is_sanitized(self):
        with self.assertLogs("terminal_routes") as logs:
            terminal_routes.log_stream_error(
                "testhost", "output", AssertionError("private output")
            )
        self.assertIn("testhost output internal AssertionError", logs.output[0])
        self.assertNotIn("private", logs.output[0])
