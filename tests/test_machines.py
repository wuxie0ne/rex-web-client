import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import web

from https_endpoint import HttpsEndpoint
from machines import HttpsTargets, Machines
from tests.web_client import signed_in_client


class Management(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.dir / "data" / "machines.json"
        self.config = {
            "ade_hosts": {h: {"socket": str(self.dir / h)} for h in ("local", "build")}
        }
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
        url = "/api/local/events"
        for field, status in (("Cookie", 401), ("Origin", 403)):
            response = await self.client.get(
                url, headers={**self.headers, field: "invalid"}
            )
            self.assertEqual(response.status, status)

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

    async def test_queued_update_rechecks_original_login(self):
        valid = True
        action = {
            "action": "rename",
            "id": "local",
            "label": "Changed",
            "revision": self.m.revision,
        }
        async with self.m.lock:
            waiting = asyncio.create_task(self.m.update(action, lambda: valid))
            await asyncio.sleep(0)
            valid = False
        with self.assertRaises(web.HTTPUnauthorized):
            await waiting
        self.assertFalse(self.state.exists())

    async def test_disconnect_releases_only_the_old_registration(self):
        old, new = AsyncMock(), AsyncMock()
        self.m.clients["local"] = {old}

        async def connect_again():
            self.m.clients.setdefault("local", set()).add(new)

        await self.m.disconnect("local", AsyncMock(close=connect_again))
        old.close.assert_awaited_once()
        new.close.assert_not_called()
        self.m.clients.clear()

    async def test_fixed_hosts(self):
        local, h = "local", "build"
        for op in ("remove", "disable"):
            await self.post(op, id=h, status=403)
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
