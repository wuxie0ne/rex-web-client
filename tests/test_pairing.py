"""Private invitations, gateway registration, revocation and recovery over real TLS."""

import asyncio
import json
import secrets
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.ade_fixture import admin, host_at
from tests.hc_fixture import isolated_hc
from tests.host_client import HostClient
from tests.https_e2e import tls_fixture
from tests.task_fixture import task
from tests.web_client import signed_in_client


class HostInvitations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.url = "https://test.lab.ts.net:8443"
        socket = await self.enterAsyncContext(
            host_at(self.state, self.state / "unused", remote=True)
        )
        self.local = HostClient(socket)
        self.remote = HostClient(self.state / "remote.sock")
        self.token = secrets.token_urlsafe(32)

    async def issue(self):
        data = await self.local.request("pair/admin", {"origin": self.url})
        return data["code"]

    async def attempt(self, code):
        async with (
            self.remote.connection() as client,
            client.post(
                "/v1/pair",
                json={"origin": self.url, "code": code, "token": self.token},
            ) as response,
        ):
            return response.status

    async def test_rejects_mismatched_host(self):
        async with (
            self.local.connection() as client,
            client.get(
                "/v1/terminals", headers={"X-ADE-Host": str(uuid.uuid4())}
            ) as response,
        ):
            self.assertEqual(response.status, 409)

    async def test_one_use_and_private_admin(self):
        async with self.remote.connection() as client:
            for path in ("agents", "terminals", "files/tree"):
                async with client.get("/v1/" + path) as response:
                    self.assertEqual(response.status, 401)
            async with client.post(
                "/v1/pair/admin", json={"origin": self.url}
            ) as response:
                self.assertEqual(response.status, 401)
            code = await self.issue()
            hint = await self.remote.request("pair")
            self.assertNotIn(code, json.dumps(hint))
            self.assertEqual(hint["ticket"], code[:4])
            results = await asyncio.gather(self.attempt(code), self.attempt(code))
            self.assertEqual(sorted(results), [200, 410])
            headers = {"Authorization": "Bearer " + self.token}
            async with client.get("/v1/agents", headers=headers) as response:
                self.assertEqual(response.status, 200)
            async with client.post(
                "/v1/pair/admin", headers=headers, json={"revoke": True}
            ) as response:
                self.assertEqual(response.status, 403)
            await self.local.request("pair/admin", {"revoke": True})
            async with client.get("/v1/agents", headers=headers) as response:
                self.assertEqual(response.status, 401)

    async def test_expiry_replacement_and_attempt_budget(self):
        old = await self.issue()
        current = await self.issue()
        for _ in range(5):
            self.assertEqual(await self.attempt(old), 401)
        self.assertEqual(await self.attempt(current), 410)
        self.assertEqual(await self.attempt((await self.issue()).lower()), 200)
        state = self.state / "gateways.json"
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.token, state.read_text())

    async def test_removal_revokes_only_the_requesting_gateway(self):
        self.assertEqual(await self.attempt(await self.issue()), 200)
        first = {"Authorization": "Bearer " + self.token}
        self.token = secrets.token_urlsafe(32)
        self.assertEqual(await self.attempt(await self.issue()), 200)
        second = {"Authorization": "Bearer " + self.token}
        async with self.remote.connection() as client:
            async with client.post("/v1/unpair", json={}, headers=first) as response:
                self.assertEqual(response.status, 200)
            for headers, status in [(first, 401), (second, 200)]:
                async with client.get("/v1/agents", headers=headers) as response:
                    self.assertEqual(response.status, status)


class Registration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.state = self.root / "web/machines.json"
        self.host = self.root / "remote"
        self.hc = await self.enterAsyncContext(isolated_hc())
        self.socket = await self.enterAsyncContext(
            host_at(self.host, self.hc, remote=True)
        )
        self.url, _ = await self.enterAsyncContext(
            tls_fixture(self.root, self.host / "remote.sock")
        )
        config = {
            "ade_hosts": {
                "studio": {"socket": str(self.root / "other.sock"), "label": "Studio"}
            },
            "ade_pair_targets": [self.url],
        }
        self.client, self.headers = await signed_in_client(
            self, self.state.parent, config, ca=self.root / "cert.pem"
        )
        self.code = await self.issue()

    async def view(self):
        async with self.client.get("/api/machines", headers=self.headers) as res:
            self.assertEqual(res.status, 200)
            return await res.json()

    async def issue(self):
        result = await admin({}, self.host, {"origin": self.url})
        return result["code"]

    async def post(self, action="pair", status=200, **fields):
        data = (
            {"url": self.url, "code": self.code, "label": "Build"}
            if action == "pair"
            else {}
        )
        response = await self.client.post(
            "/api/machines",
            json={
                "revision": (await self.view())["revision"],
                "action": action,
                **data,
                **fields,
            },
            headers=self.headers,
        )
        self.assertEqual(
            response.status,
            status,
            await response.text() if response.status != status else "",
        )
        if status == 200:
            return await response.json()

    async def assert_not_paired(self):
        self.assertEqual(
            [row["id"] for row in (await self.view())["hosts"]], ["studio"]
        )
        self.assertFalse(list((self.state.parent / "paired").glob("*")))
        grants = self.host / "gateways.json"
        self.assertFalse(grants.exists() and json.loads(grants.read_text()))

    async def test_rotate_disabled_host(self):
        h = (await self.post())["hosts"][-1]["id"]
        await self.post("disable", id=h)
        self.code = await self.issue()
        result = await self.post(id=h)
        self.assertTrue(result["revoked"])
        row = result["hosts"][-1]
        self.assertEqual(row["id"], h)
        self.assertFalse(row["enabled"] or row["available"])
        self.assertNotIn("key_id", row)
        self.assertFalse((self.state.parent / "paired" / f"{h}.key").exists())
        self.assertEqual(len(json.loads((self.host / "gateways.json").read_text())), 1)
        await self.post("enable", id=h)
        self.assertEqual((await self.post("check", id=h))["count"], 0)

    async def test_register_pause_resume_and_remove(self):
        result = await self.post(url=self.url + "/")
        row = result["hosts"][-1]
        h = row["id"]
        self.assertTrue(row["files"] and row["available"])
        self.assertFalse(row["fixed"])
        self.assertEqual(row["runtime"], "ade")
        self.assertEqual(row["address"], self.url)
        path = self.state.parent / "paired" / f"{h}.key"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for folder in (path.parent, self.state.parent):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        for text in (
            json.dumps(result),
            self.state.read_text(),
            (self.host / "gateways.json").read_text(),
        ):
            self.assertNotIn(self.code, text)
            self.assertNotIn(path.read_text(), text)
            self.assertNotIn(str(path), text)
        self.assertEqual((await self.post("check", id=h))["count"], 0)
        await self.post(status=409)
        paused = await self.post("disable", id=h)
        self.assertFalse(paused["hosts"][-1]["available"])
        self.assertFalse(json.loads(self.state.read_text())[h]["enabled"])
        for suffix in (f"{h}/files/tree", f"{h}/sessions", f"ade/{h}/agents"):
            response = await self.client.get("/api/" + suffix, headers=self.headers)
            self.assertEqual(response.status, 404)
        await self.post("enable", id=h)
        self.assertEqual((await self.post("check", id=h))["count"], 0)
        result = await self.post("remove", id=h)
        self.assertTrue(result["revoked"])
        self.assertFalse(path.exists())
        await self.assert_not_paired()

    async def test_policy_input_and_revision_before_dial(self):
        for bad in (
            "http://node.test",
            "https://other.test/path",
            "https://1.2.3.4",
            False,
            {},
            None,
        ):
            await self.post(status=400, url=bad)
        await self.post(status=403, url="https://other.test")
        await self.post(status=409, label="Studio")
        await self.post(status=409, revision="stale")
        await self.post(status=400, token_file="/not/a/setting")
        await self.post(status=400, code="1234")
        await self.assert_not_paired()
        # A rejected request must leave the original invitation usable.
        await self.post()

    async def test_mismatch_no_partial_host_and_no_code_replay(self):
        wrong = ("B" if self.code[0] == "A" else "A") + self.code[1:]
        await self.post(status=400, code=wrong)
        await self.assert_not_paired()
        self.state.mkdir()
        await self.post(status=500)
        await self.assert_not_paired()
        self.state.rmdir()
        await self.post(status=400)

    async def test_pause_rejects_requests_waiting_for_the_body(self):
        h = (await self.post())["hosts"][-1]["id"]
        launch = task(launch={"host": h, "program": "shell", "cwd": str(self.root)})

        async def delayed_body(data):
            # Expect: 100-continue means the Go handler pinned its endpoint
            # and has started reading before aiohttp asks us for any bytes.
            await self.post("disable", id=h)
            await self.post("enable", id=h)
            yield json.dumps(data).encode()

        async with asyncio.timeout(10):
            for path, payload, status in (
                (f"/api/{h}/files/save", {}, 410),
                (
                    f"/api/{h}/sessions",
                    {"action": "create", "key": secrets.token_hex(16)},
                    410,
                ),
                ("/api/tasks", launch, 409),
            ):
                async with self.client.post(
                    path,
                    data=delayed_body(payload),
                    expect100=True,
                    headers={**self.headers, "Content-Type": "application/json"},
                ) as res:
                    self.assertEqual(res.status, status, path)
        self.assertEqual(
            (await HostClient(self.socket).request("terminals"))["terminals"], []
        )
        async with self.client.get("/api/tasks", headers=self.headers) as res:
            self.assertNotIn(launch["id"], (await res.json())["tasks"])

    async def test_revoke_cuts_an_open_remote_stream_but_keeps_local_access(self):
        row = (await self.post())["hosts"][-1]
        h = row["id"]
        local = HostClient(self.socket)
        async with (
            self.client.ws_connect(
                f"/api/{h}/events", headers=self.headers
            ) as remote_feed,
            local.stream("terminals/events") as local_feed,
        ):
            await asyncio.gather(remote_feed.receive_json(), local_feed.receive_json())
            await admin({}, self.host, {"revoke": True})
            async with asyncio.timeout(5):
                while not remote_feed.closed:
                    await remote_feed.receive()
            self.assertFalse(local_feed.closed)
            self.assertEqual((await local.request("terminals"))["terminals"], [])
        # A remote credential rejection must not log out the browser.
        check = await self.client.post(
            "/api/machines", headers=self.headers, json={"action": "check", "id": h}
        )
        self.assertEqual(check.status, 502)
        self.assertEqual(check.headers.get("X-ADE-Error"), "credentials")
        overview = await self.client.get(f"/api/{h}/overview", headers=self.headers)
        self.assertEqual(overview.status, 502)
        self.assertEqual((await overview.json())["error"], "credentials")
        agents = await self.client.get(f"/api/ade/{h}/agents", headers=self.headers)
        self.assertEqual(agents.status, 502)
        self.assertEqual(agents.headers.get("X-ADE-Error"), "credentials")
        tid = str(uuid.uuid4())
        for route, query in (
            ("events", {}),
            ("terminal", {"session_id": "term:" + tid, "block_id": tid}),
        ):
            async with self.client.ws_connect(
                f"/api/{h}/{route}", headers=self.headers, params=query
            ) as ws:
                await asyncio.wait_for(ws.receive(), 3)
                self.assertEqual(ws.close_code, 4403)
        result = await self.post("remove", id=row["id"])
        self.assertFalse(result["revoked"])
        await self.assert_not_paired()
