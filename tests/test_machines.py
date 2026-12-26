import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import web

from machines import COLORS, HttpsTargets, Machines
from rexapi import HttpsEndpoint, Rex
from tests.web_client import signed_in_client


class Management(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.dir / "data" / "machines.json"
        self.config = {"https_targets": ["https://lab.test"]}
        self.m = Machines(self.config, self.state)
        self.client, self.headers = await signed_in_client(self, self.m)

    async def post(self, op, *, status=200, **fields):
        res = await self.client.post(
            "/api/machines",
            json={"action": op, "revision": self.m.revision, **fields},
            headers=self.headers,
        )
        if status is not None:
            self.assertEqual(res.status, status, op)
        return res

    async def test_events_require_login_and_same_origin(self):
        url = f"/api/{self.m.local}/events"
        for field, status in (("Cookie", 401), ("Origin", 403)):
            response = await self.client.get(
                url, headers={**self.headers, field: "invalid"}
            )
            self.assertEqual(response.status, status)

    def test_rex_actions_follow_the_origin_and_never_an_ade_host(self):
        self.state.parent.mkdir(exist_ok=True, parents=True)
        self.state.write_text(
            json.dumps(
                {
                    "remote": {
                        "label": "Studio",
                        "url": "https://a.lab.test",
                        "enabled": True,
                    },
                }
            )
        )
        config = {
            "local_id": "dev",
            "https_targets": ["*.lab.test"],
            "ade_hosts": {"studio": {"socket": str(self.dir / "host.sock")}},
            "rex_actions": {
                "local": ["scratch", "scratch"],
                "https://a.lab.test": ["ask"],
            },
        }
        registry = Machines(config, self.state)
        self.assertEqual(registry.allowed_actions("dev"), ("scratch",))
        self.assertEqual(registry.allowed_actions("remote"), ("ask",))
        self.assertEqual(registry.allowed_actions("studio"), ())
        self.assertEqual(registry.allowed_actions("absent"), ())
        self.assertEqual(
            {h["id"] for h in registry.view()["hosts"] if h.get("rexActions")},
            {"dev", "remote"},
        )
        registry.rows["remote"]["enabled"] = False
        self.assertEqual(registry.allowed_actions("remote"), ())
        registry.rows["remote"].update(enabled=True, url="https://b.lab.test")
        self.assertEqual(registry.allowed_actions("remote"), ())
        independent = Machines({**config, "rex_local": False}, self.state)
        self.assertFalse(any(h.get("rexActions") for h in independent.view()["hosts"]))

    def test_rex_actions_accept_only_concrete_scopes_and_configured_names(self):
        for rules in (
            [],
            {"local": "scratch"},
            {"local": [1]},
            {"local": ["pane.split"]},
            {"dev": ["test"]},
            {"https://*.lab.test": ["test"]},
        ):
            with self.subTest(rules=rules), self.assertRaises((ValueError, TypeError)):
                Machines({"rex_actions": rules}, self.state)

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
                    await self.post("check", url=bad, status=403)
                    await self.post("add", url=bad, label="Test", status=400)
                    with self.assertRaises(KeyError):
                        self.m.https[bad]
            rex.assert_not_called()
            rex.return_value.__aenter__.return_value.call.side_effect = [
                {"rex_version": "1.0.1", "api_revision": 31},
                {"sessions": []},
            ]
            response = await self.post("add", url=url, label="Test")
            rex.assert_called_once_with(HttpsEndpoint(url))
        h = (await response.json())["hosts"][-1]["id"]
        await self.post("disable", id=h)
        await self.post("enable", id=h)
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
                await self.post("check", url=url, status=403)
                await self.post("add", url=url, label="X", status=400)
            await self.post("add", url=trusted, alias="dev-ts", label="X", status=400)
            rex.assert_not_called()
            rex.side_effect = ConnectionError()
            await self.post("add", url=trusted, label="X", status=502)
            self.assertFalse(self.state.exists())
        with patch.object(self.m, "check", AsyncMock(return_value={})):
            response = await self.post("add", url=trusted, label="X")
            row = (await response.json())["hosts"][-1]
            h = row["id"]
            self.assertFalse(row["files"])
            self.assertEqual(await self.m.path(h), HttpsEndpoint(trusted))
            self.assertFalse(Machines(self.config, self.state).available(h))
            for op in ("tree", "preview", "download", "write"):
                response = await self.client.get(
                    f"/api/{h}/files/{op}", headers=self.headers
                )
                self.assertEqual(response.status, 403, op)
            await self.post("disable", id=h)
            await self.post("enable", id=h)
            await self.post("remove", id=h)
            self.assertNotIn(h, Machines(self.config, self.state).rows)

    async def test_auth_and_local_protection(self):
        anonymous = await self.client.get(
            "/api/machines", headers={**self.headers, "Cookie": ""}
        )
        self.assertEqual(anonymous.status, 401)
        foreign = await self.client.post(
            "/api/machines", headers={**self.headers, "Origin": "https://evil.invalid"}
        )
        self.assertEqual(foreign.status, 403)
        await self.post("check", alias="legacy", status=403)
        await self.post("add", alias="legacy", label="old", status=400)
        await self.post("remove", id="local", status=403)
        await self.post("disable", id="local", status=403)
        self.assertFalse(self.state.exists())

    async def test_upgrade_preserves_https_identity_and_original_registry(self):
        old = {
            "A": {"alias": "former", "label": "Removed", "enabled": True},
            "B": {
                "url": "https://lab.test",
                "label": "Keep",
                "enabled": True,
                "fileSSH": "former",
                "color": "rose",
                "icon": "cube",
            },
        }
        self.state.parent.mkdir(exist_ok=True)
        self.state.write_text(json.dumps(old))
        registry = Machines(self.config, self.state)
        self.assertFalse(registry.available("A"))
        self.assertEqual(await registry.path("B"), HttpsEndpoint("https://lab.test"))
        row = registry.view()["hosts"][-1]
        self.assertEqual((row["id"], row["icon"], row["color"]), ("B", "cube", "rose"))
        self.assertFalse(row["files"])
        self.assertNotIn("former", json.dumps(registry.view()))
        self.assertEqual(json.loads(self.state.read_text()), old)
        await registry.update(
            {
                "action": "rename",
                "id": "B",
                "label": "New",
                "revision": registry.revision,
            }
        )
        self.assertEqual(
            json.loads(self.state.with_suffix(".json.before-https").read_text()), old
        )
        self.assertNotIn("former", self.state.read_text())

    async def test_host_appearance(self):
        self.m.check = AsyncMock()
        local = self.m.local
        default_color = self.m.view()["nextColor"]
        added = await self.post("add", label="demo", url="https://lab.test")
        remote = (await added.json())["hosts"][-1]
        h = remote["id"]
        self.assertEqual(remote["color"], default_color)
        self.assertNotEqual(remote["color"], self.m.rows[local]["color"])
        self.assertEqual(remote["icon"], "remote")
        socket = AsyncMock()
        self.m.clients[h] = {socket}
        for host in (local, h):
            await self.post(
                "appearance",
                id=host,
                icon="chip",
                color="rose",
                url="https://ignored.test",
            )
        self.assertEqual(self.m.rows[h]["url"], "https://lab.test")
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
            await self.post("appearance", id=h, **invalid, status=400)
        with patch.object(self.m, "save", side_effect=OSError):
            await self.post("appearance", id=h, color="blue", status=500)
        self.assertEqual(self.m.rows, saved.rows)
        await self.post("remove", id=h)
        created = await self.post(
            "add", url="https://lab.test", label="custom", color="teal", icon="code"
        )
        custom = (await created.json())["hosts"][-1]
        self.assertEqual((custom["color"], custom["icon"]), ("teal", "code"))

    def test_legacy_appearance(self):
        self.state.parent.mkdir(parents=True, exist_ok=True)
        records = {
            f"device{i}": {
                "label": str(i),
                "url": f"https://dev{i}.test",
                "enabled": True,
            }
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
        self.m.check = AsyncMock()
        await self.post(
            "add",
            url="https://lab.test",
            label="开发",
            id="C",
            socket="/tmp/not-allowed",
            status=400,
        )
        res = await self.post("add", url="https://lab.test", label="开发")
        row = (await res.json())["hosts"][-1]
        h = row["id"]
        self.assertNotIn(h, ["B", "C"])
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        await self.post("remove", id=h, revision=rev, status=409)
        await self.post("rename", id=h, label="测试")
        self.assertEqual(Machines(self.config, self.state).rows[h]["label"], "测试")
        self.assertFalse(Machines({}, self.state).available(h))
        sock = AsyncMock()
        self.m.clients[h] = {sock}
        await self.post("disable", id=h)
        sock.close.assert_awaited_once()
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
        await self.post("enable", id=h)
        await self.post("remove", id=h)
        self.assertNotIn(h, Machines(self.config, self.state).rows)
        self.assertEqual(await self.m.path("local"), self.m.socket)

    async def test_concurrent_edits(self):
        rev = self.m.revision
        results = await asyncio.gather(
            *(
                self.post("rename", revision=rev, id="local", label=name, status=None)
                for name in ("one", "two")
            )
        )
        self.assertEqual(sorted(r.status for r in results), [200, 409])
        with patch("state_file.os.replace", side_effect=OSError):
            await self.post("rename", id="local", label="lost", status=500)
        self.assertEqual(self.m.rows, Machines(self.config, self.state).rows)
