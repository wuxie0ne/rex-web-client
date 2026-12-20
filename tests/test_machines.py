import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import server
from machines import COLORS, Forward, HttpsTargets, Machines, candidates
from rexapi import HttpsEndpoint, Rex


class Management(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.dir / "data" / "machines.json"
        self.config = {"ssh_targets": ["dev-ts", "-oBad", "*", "a/b"]}
        self.m = Machines(self.config, self.state)
        self.enterContext(
            patch.object(server, "sessions", {"ok": time.monotonic() + 120})
        )
        self.enterContext(patch.object(server, "codes", {}))
        self.enterContext(patch("builtins.print"))
        self.client = await self.enterAsyncContext(
            TestClient(TestServer(server.make_app([], registry=self.m)))
        )
        self.headers = {
            "Host": server.urlsplit(server.origin).netloc,
            "Origin": server.origin,
            "Cookie": server.cookie + "=ok",
        }

    async def post(self, op, **fields):
        return await self.client.post(
            "/api/machines",
            json={"action": op, "revision": self.m.revision, **fields},
            headers=self.headers,
        )

    async def test_events_require_login_and_same_origin(self):
        url = f"/api/{self.m.local}/events"
        for field, status in (("Cookie", 401), ("Origin", 403)):
            response = await self.client.get(
                url, headers={**self.headers, field: "invalid"}
            )
            self.assertEqual(response.status, status)

    def test_literal_targets(self):
        (self.dir / ".ssh").mkdir()
        (self.dir / ".ssh/config").write_text("""Host * github.com
Host legit-ts other-ts # comment-ts
Host *.test-ts !forbidden-ts
Host lab build
""")
        with patch.object(Path, "home", return_value=self.dir):
            self.assertEqual(
                candidates({}), ["build", "github.com", "lab", "legit-ts", "other-ts"]
            )
            self.assertEqual(candidates({"ssh_targets": []}), [])

    def test_ssh_allowlist_is_an_array(self):
        for invalid in ("dev-ts", None, [1]):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValueError, "ssh_targets"),
            ):
                candidates({"ssh_targets": invalid})

    async def test_redirect_denied_before_follow(self):
        hits = []

        async def redirect(request):
            hits.append(request.path)
            raise web.HTTPFound("/other")

        app = web.Application()
        app.router.add_get("/{path:.*}", redirect)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        sock = str(self.dir / "redirect.sock")
        await web.UnixSite(runner, sock).start()
        with self.assertRaisesRegex(ConnectionError, "redirects"):
            async with Rex(sock):
                self.fail("redirect unexpectedly accepted")
        self.assertEqual(hits, ["/api/control"])

    def test_https_pattern_syntax(self):
        for invalid in (
            "https://*.example.test",
            ["*"],
            ["https://*"],
            ["http://*.example.test"],
            ["https://*.test"],
            ["*.test"],
            ["*.example.test/"],
            ["*.example.test:*"],
            ["https://x.*.example.test"],
            ["https://*.*.test"],
            ["https://*.example.test:*"],
            ["https://*.example.test/path"],
            ["https://*.example.test:65536"],
            ["https://user@*.example.test"],
            [None],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                HttpsTargets(invalid)
        targets = HttpsTargets(
            ["*.example.test", "https://*.example.test", "https://exact.other.test"]
        )
        self.assertEqual(
            targets.rules, ["https://*.example.test", "https://exact.other.test"]
        )
        for url in (
            "https://a.example.test",
            "https://dev-1.example.test",
            "https://exact.other.test",
        ):
            self.assertEqual(targets[url], HttpsEndpoint(url))
        for url in (
            "https://example.test",
            "https://a.b.example.test",
            "https://a.example.test:8443",
            "https://a.example.test.other",
            "https://a.example.test@other.test",
            "https://a.example.test/",
            "https://*.example.test",
            "https://-bad.example.test",
            "https://a-bad-.example.test",
            "https://a.example.test:443",
        ):
            self.assertNotIn(url, targets)

    async def test_https_pattern_lifecycle(self):
        rule = "https://rex-*.private.test:8443"
        url = "https://rex-dev-01.private.test:8443"
        self.m.https = HttpsTargets([rule])
        self.assertEqual(self.m.view()["httpsTargets"], [rule])
        with patch("machines.Rex") as rex:
            for bad in (
                rule,
                url + "/",
                url + "?x",
                url + "#x",
                url.replace(":8443", ""),
                url.replace("dev-01", ""),
                url.replace("dev-01", "a.b"),
                url.replace("dev-01", "a@other"),
                url.replace("dev-01", "a" * 60),
                url.replace("rex-", ""),
                url.replace(".test", ".test.other"),
                url.replace("rex-", "other-rex-"),
                url.replace("dev-01", "a%2eb"),
            ):
                with self.subTest(bad=bad):
                    self.assertEqual((await self.post("check", url=bad)).status, 403)
                    self.assertEqual(
                        (await self.post("add", url=bad, label="Test")).status, 400
                    )
                    self.assertEqual(
                        (
                            await self.post("checkFileSSH", url=bad, fileSSH="dev-ts")
                        ).status,
                        403,
                    )
                    with self.assertRaises(KeyError):
                        self.m.https[bad]
            rex.assert_not_called()
            rex.return_value.__aenter__.return_value.call.side_effect = [
                {"rex_version": "1.0.1", "api_revision": 31},
                {"sessions": []},
            ]
            response = await self.post("add", url=url, label="Test")
            self.assertEqual(response.status, 200)
            rex.assert_called_once_with(HttpsEndpoint(url))
        h = (await response.json())["hosts"][-1]["id"]
        self.assertEqual((await self.post("disable", id=h)).status, 200)
        self.assertEqual((await self.post("enable", id=h)).status, 200)
        restored = Machines({**self.config, "https_targets": [rule]}, self.state)
        self.assertEqual(await restored.path(h), HttpsEndpoint(url))
        self.assertNotIn("*", self.state.read_text())
        self.assertFalse(Machines(self.config, self.state).available(h))

    async def test_https_restrictions(self):
        trusted = "https://dev.example.test:8443"
        self.m.https = HttpsTargets([trusted])
        with patch("machines.Rex") as rex:
            for url in [
                "http://host.test",
                "https://host.test/path",
                "https://user@host.test",
                "https://host.test?foo=1",
                "https://127.0.0.1",
                "https://host.test#footer",
                "https://host.test:99999",
                "https://*.test",
            ]:
                with self.assertRaises(ValueError):
                    HttpsEndpoint(url)
            for url in [trusted + "/path", "https://untrusted.test", 123, [], None]:
                self.assertEqual((await self.post("check", url=url)).status, 403)
                self.assertEqual(
                    (await self.post("add", url=url, label="X")).status, 400
                )
            self.assertEqual(
                (await self.post("add", url=trusted, alias="dev-ts", label="X")).status,
                400,
            )
            rex.assert_not_called()
            rex.side_effect = ConnectionError()
            self.assertEqual(
                (await self.post("add", url=trusted, label="X")).status, 502
            )
            self.assertFalse(self.state.exists())
        with patch.object(self.m, "check", AsyncMock(return_value={})):
            response = await self.post("add", url=trusted, label="X")
            row = (await response.json())["hosts"][-1]
            h = row["id"]
            self.assertFalse(row["files"])
            self.assertEqual(await self.m.path(h), HttpsEndpoint(trusted))
            self.assertFalse(Machines(self.config, self.state).available(h))
            for op in ("tree", "preview", "download", "write"):
                self.assertEqual(
                    (
                        await self.client.get(
                            f"/api/{h}/files/{op}", headers=self.headers
                        )
                    ).status,
                    403,
                )
            self.assertEqual((await self.post("disable", id=h)).status, 200)
            self.assertEqual((await self.post("enable", id=h)).status, 200)
            self.assertEqual((await self.post("remove", id=h)).status, 200)
            self.assertNotIn(h, Machines(self.config, self.state).rows)

    async def test_auth_and_alias(self):
        self.assertEqual(candidates(self.config), ["dev-ts"])
        self.assertEqual(
            (
                await self.client.get(
                    "/api/machines", headers={**self.headers, "Cookie": ""}
                )
            ).status,
            401,
        )
        self.assertEqual(
            (
                await self.client.post(
                    "/api/machines",
                    headers={**self.headers, "Origin": "https://evil.invalid"},
                )
            ).status,
            403,
        )
        with patch("machines.asyncio.create_subprocess_exec") as spawn:
            for alias in [
                "other-ts",
                "-oBad",
                "a/b",
                "dev-ts;x",
                "dev-ts\n",
                ["dev-ts"],
            ]:
                self.assertEqual((await self.post("check", alias=alias)).status, 403)
                self.assertEqual(
                    (await self.post("add", alias=alias, label="n")).status, 400
                )
            spawn.assert_not_called()
        for h in ("local",):
            self.assertEqual((await self.post("remove", id=h)).status, 403)
            self.assertEqual((await self.post("disable", id=h)).status, 403)
        self.assertFalse(self.state.exists())

    async def test_https_optional_ssh_identity(self):
        origin = "https://rex.example.test"
        cfg = {**self.config, "https_targets": [origin]}
        self.m.https = HttpsTargets([origin])
        with (
            patch("machines.Forward") as forward,
            patch("machines.Rex") as rex,
            patch.object(self.m, "check", AsyncMock()),
        ):
            tunnel = forward.return_value
            tunnel.path = AsyncMock(return_value="/test/socket")
            tunnel.close = AsyncMock()
            rpc = rex.return_value.__aenter__.return_value.call
            for invalid in ("dev-ts/other", "attacker", ["dev-ts"]):
                self.assertEqual(
                    (
                        await self.post("checkFileSSH", url=origin, fileSSH=invalid)
                    ).status,
                    403,
                )
            forward.assert_not_called()
            for other in ("mismatch", None):
                rpc.side_effect = [{"host_id": "one"}, {"host_id": other}]
                res = await self.post("add", label="Demo", url=origin, fileSSH="dev-ts")
                self.assertEqual(res.status, 409)
                self.assertFalse(self.state.exists())
            self.assertEqual(tunnel.close.await_count, 2)
            rpc.side_effect = [{"host_id": "one"}] * 2
            row = (
                await (
                    await self.post("add", label="Demo", url=origin, fileSSH="dev-ts")
                ).json()
            )["hosts"][-1]
            h = row["id"]
            self.assertTrue(row["files"])
            self.assertEqual(Machines(cfg, self.state).alias(h), "dev-ts")
            self.assertEqual(await self.m.path(h), HttpsEndpoint(origin))
            revoked = Machines({**cfg, "ssh_targets": []}, self.state)
            self.assertFalse(revoked.has_files(h))
            self.assertTrue(revoked.available(h))
            self.assertEqual(
                (await self.post("fileSSH", id=h, fileSSH=None)).status, 200
            )
            self.assertFalse(self.m.has_files(h))
            self.assertTrue(self.m.available(h))
            with self.assertRaises(web.HTTPForbidden):
                self.m.alias(h)
            self.assertNotIn("fileSSH", Machines(cfg, self.state).rows[h])

    async def test_host_appearance(self):
        local = self.m.local
        default_color = self.m.view()["nextColor"]
        added = await self.post("add", label="demo", alias="dev-ts")
        remote = (await added.json())["hosts"][-1]
        h = remote["id"]
        self.assertEqual(remote["color"], default_color)
        self.assertNotEqual(remote["color"], self.m.rows[local]["color"])
        self.assertEqual(remote["icon"], "remote")
        bound = self.m.rows[h]
        socket = AsyncMock()
        self.m.clients[h] = {socket}
        for host in (local, h):
            self.assertEqual(
                (
                    await self.post(
                        "appearance",
                        id=host,
                        icon="chip",
                        color="rose",
                        alias="ignored",
                    )
                ).status,
                200,
            )
        self.assertIs(self.m.rows[h], bound)
        self.assertEqual(bound["alias"], "dev-ts")
        socket.close.assert_not_called()
        saved = Machines(self.config, self.state)
        self.assertEqual(saved.rows, self.m.rows)
        for row in saved.rows.values():
            self.assertEqual((row["color"], row["icon"]), ("rose", "chip"))
        for invalid in (
            {"icon": "<svg>"},
            {"color": "url(foo)"},
            {"color": []},
            {"icon": None},
        ):
            self.assertEqual(
                (await self.post("appearance", id=h, **invalid)).status, 400
            )
        with patch.object(self.m, "save", side_effect=OSError):
            self.assertEqual(
                (await self.post("appearance", id=h, color="blue")).status, 500
            )
        self.assertEqual(self.m.rows, saved.rows)
        self.assertEqual((await self.post("remove", id=h)).status, 200)
        created = await self.post(
            "add", alias="dev-ts", label="custom", color="teal", icon="code"
        )
        self.assertEqual(created.status, 200)
        custom = (await created.json())["hosts"][-1]
        self.assertEqual((custom["color"], custom["icon"]), ("teal", "code"))

    def test_legacy_appearance(self):
        self.state.parent.mkdir(parents=True, exist_ok=True)
        records = {
            f"device{i}": {"label": str(i), "alias": f"dev{i}", "enabled": True}
            for i in range(16)
        }
        records["device15"]["color"] = COLORS[0]
        raw = json.dumps(records)
        self.state.write_text(raw)
        legacy = Machines(self.config, self.state)
        self.assertEqual(len({row["color"] for row in legacy.rows.values()}), 17)
        self.assertEqual(legacy.rows["device15"]["color"], COLORS[0])
        self.assertEqual(legacy.rows, Machines(self.config, self.state).rows)
        self.assertEqual(self.state.read_text(), raw)

    async def test_lifecycle(self):
        rev = self.m.revision
        res = await self.post(
            "add", alias="dev-ts", label="开发", id="C", socket="/tmp/not-allowed"
        )
        row = (await res.json())["hosts"][-1]
        h = row["id"]
        self.assertNotIn(h, ["B", "C"])
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertEqual((await self.post("remove", id=h, revision=rev)).status, 409)
        self.assertEqual((await self.post("rename", id=h, label="测试")).status, 200)
        self.assertEqual(Machines(self.config, self.state).rows[h]["label"], "测试")
        self.assertFalse(
            Machines(dict(self.config, ssh_targets=[]), self.state).available(h)
        )
        self.assertEqual(self.m.alias(h), "dev-ts")
        sock = AsyncMock()
        self.m.clients[h] = {sock}
        f = self.m.forward(h)
        self.assertEqual((await self.post("disable", id=h)).status, 200)
        sock.close.assert_awaited_once()
        self.assertTrue(f.retired)
        self.assertEqual(
            (
                await self.client.get(f"/api/{h}/files/tree", headers=self.headers)
            ).status,
            404,
        )
        self.assertEqual(
            (await self.client.get(f"/api/{h}/sessions", headers=self.headers)).status,
            404,
        )
        self.assertEqual((await self.post("enable", id=h)).status, 200)
        self.assertEqual((await self.post("remove", id=h)).status, 200)
        self.assertNotIn(h, Machines(self.config, self.state).rows)
        self.assertEqual(await self.m.path("local"), self.m.socket)

    async def test_concurrent_edits(self):
        rev = self.m.revision
        results = await asyncio.gather(
            *(
                self.post("rename", revision=rev, id="local", label=name)
                for name in ("one", "two")
            )
        )
        self.assertEqual(sorted(r.status for r in results), [200, 409])
        with patch("machines.os.replace", side_effect=OSError):
            self.assertEqual(
                (await self.post("rename", id="local", label="lost")).status, 500
            )
        self.assertEqual(self.m.rows, Machines(self.config, self.state).rows)

    async def test_uid(self):
        proc = AsyncMock()
        proc.returncode = 0
        proc.stdout.readline.return_value = b"1002:bad\n"
        with patch(
            "machines.asyncio.create_subprocess_exec", return_value=proc
        ) as spawn:
            with self.assertRaises(OSError):
                await Forward("dev-ts").path()
            self.assertEqual(spawn.await_count, 1)
