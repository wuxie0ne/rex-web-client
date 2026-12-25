"""Private invitations, gateway registration, revocation and recovery over real TLS."""

import asyncio
import io
import json
import os
import secrets
import tempfile
import unittest
import uuid
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import web

import server
from ade import link, pairing, remote, tailnet
from ade.endpoint import CredentialsRejected, Endpoint
from machines import HttpsTargets, Machines
from task_checks import CHECKS
from tests.ade_fixture import host_at
from tests.hc_fixture import isolated_hc
from tests.https_e2e import tls_fixture
from tests.test_tasks import task
from tests.web_client import signed_in_client


class HostInvitations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.url = "https://test.lab.ts.net:8443"
        socket = await self.enterAsyncContext(
            host_at(self.state, self.state / "unused", remote=True)
        )
        self.local = Endpoint.from_config({"socket": socket})
        self.remote = Endpoint.from_config({"socket": self.state / "remote.sock"})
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
        with patch.object(pairing, "LIFETIME", -1):
            expired = await self.issue()
        self.assertEqual(await self.attempt(expired), 410)
        old = await self.issue()
        current = await self.issue()
        for _ in range(pairing.ATTEMPTS):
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

    async def test_cli_reuses_listener_and_never_publishes_local_access(self):
        target = "unix:" + str(self.state / "remote.sock")
        node = "test.lab.ts.net"
        info = {"Self": {"DNSName": node + "."}, "CertDomains": [node]}
        existing = {
            "TCP": {"8443": {"HTTPS": True}},
            "Web": {node + ":8443": {"Handlers": {"/": {"Proxy": target}}}},
        }
        args = Namespace(url=None, revoke=False)
        with (
            patch.object(remote, "settings", return_value=({}, self.state)),
            patch.object(remote.os, "getuid", return_value=1000),
            patch.object(tailnet, "status", side_effect=[info, {}, info, existing]),
            patch.object(remote.subprocess, "run") as run,
            redirect_stdout(io.StringIO()) as out,
        ):
            await asyncio.to_thread(remote.run, args)
            first = out.getvalue().splitlines()[-1].split()[-1]
            await asyncio.to_thread(remote.run, args)
            url, second = out.getvalue().splitlines()[-1].split()
            run.assert_called_once_with(
                ["sudo", "tailscale", "serve", "--bg", "--https=8443", target],
                check=True,
            )
            self.assertEqual(url, self.url)
            self.assertEqual(await self.attempt(first), 401)
            self.assertEqual(await self.attempt(second), 200)
            args.revoke = True
            await asyncio.to_thread(remote.run, args)
            self.assertEqual(json.loads((self.state / "gateways.json").read_text()), [])
        # A private host without a token accepts anonymous local requests. It
        # must never be exposed, even if the proxy target was misconfigured.
        fake = self.state / "wrong"
        fake.mkdir()
        (fake / "remote.sock").symlink_to(self.state / "host.sock")
        with self.assertRaises(RuntimeError):
            await remote.check_listener(fake)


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
        self.config = {
            "rex_local": False,
            "ade_hosts": {"studio": {"socket": str(self.root / "other.sock")}},
            "ade_pair_targets": [self.url],
        }
        self.registry = self.load()
        self.client, self.headers = await signed_in_client(self, self.registry)
        self.checks = self.client.server.app[CHECKS]
        self.code = await self.issue()

    def load(self):
        return Machines(self.config, self.state, allow_pairing=True)

    async def issue(self):
        result = await remote.admin({}, self.host, {"origin": self.url})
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
                "revision": self.registry.revision,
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

    def assert_not_paired(self):
        self.assertEqual(list(self.registry.rows), ["studio"])
        self.assertFalse(list((self.state.parent / "paired").glob("*")))
        grants = self.host / "gateways.json"
        self.assertFalse(grants.exists() and json.loads(grants.read_text()))

    async def test_register_reload_pause_resume_and_remove(self):
        result = await self.post(url=self.url + "/")
        row = result["hosts"][-1]
        h = row["id"]
        self.assertTrue(row["files"] and row["available"])
        self.assertFalse(row["fixed"])
        self.assertEqual(row["runtime"], "ade")
        self.assertEqual(self.registry.ade[h].origin, self.url)
        path = Path(self.registry.ade[h].token_file)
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
        self.assertEqual((await self.load().check({"id": h}))["count"], 0)
        await self.post(status=409)
        original = self.registry.ade[h]
        await self.post("disable", id=h)
        self.assertTrue(original.connector.closed)
        self.assertFalse(self.registry.available(h))
        self.assertFalse(self.load().available(h))
        for suffix in (f"{h}/files/tree", f"{h}/sessions", f"ade/{h}/agents"):
            response = await self.client.get("/api/" + suffix, headers=self.headers)
            self.assertEqual(response.status, 404)
        await self.post("enable", id=h)
        self.assertEqual((await self.post("check", id=h))["count"], 0)
        restored = self.registry.ade[h]
        self.assertIsNot(restored.connector, original.connector)
        result = await self.post("remove", id=h)
        self.assertTrue(restored.connector.closed)
        self.assertTrue(result["revoked"])
        self.assertFalse(path.exists())
        self.assert_not_paired()

    async def test_policy_input_and_revision_before_dial(self):
        with patch.object(link, "exchange", new_callable=AsyncMock) as exchange:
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
            exchange.assert_not_called()
        self.assert_not_paired()
        self.assertFalse(Machines(self.config, self.state).view()["adePairing"])
        self.assertFalse(
            Machines({"ade_pair_targets": []}, self.state, allow_pairing=True).view()[
                "adePairing"
            ]
        )

    async def test_default_https_port_has_one_identity(self):
        url = pairing.origin("https://build.example.com:443/")
        self.assertEqual(url, "https://build.example.com")
        for rule in ("https://build.example.com:443", "*.example.com:443"):
            targets = HttpsTargets([rule])
            await link.check_target(url, targets)
            with self.assertRaises(web.HTTPForbidden):
                await link.check_target(url + ":8443", targets)

    async def pause_and_resume(self, h):
        await self.post("disable", id=h)
        await self.post("enable", id=h)

    async def assert_rejected_across_pause(self, h, path, payload, status=410):
        blocked, resume = asyncio.Event(), asyncio.Event()
        read = web.Request.read

        async def delayed(request):
            if request.path == path:
                blocked.set()
                await resume.wait()
            return await read(request)

        with patch.object(web.Request, "read", delayed):
            async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
                pending = tasks.create_task(
                    self.client.post(path, json=payload, headers=self.headers)
                )
                await blocked.wait()
                try:
                    await self.pause_and_resume(h)
                finally:
                    resume.set()
        async with pending.result() as response:
            self.assertEqual(response.status, status)

    async def test_pausing_during_a_slow_save_rejects_the_original_request(self):
        h = (await self.post())["hosts"][-1]["id"]
        await self.assert_rejected_across_pause(h, f"/api/{h}/files/save", {})

    async def test_pausing_during_a_session_request_prevents_launch(self):
        h = (await self.post())["hosts"][-1]["id"]
        await self.assert_rejected_across_pause(
            h, f"/api/{h}/sessions", {"action": "create", "key": secrets.token_hex(16)}
        )
        snapshot = await self.registry.ade[h].request("terminals")
        self.assertEqual(snapshot["terminals"], [])

    async def test_task_launch_does_not_cross_a_pause_while_reading_the_body(self):
        h = (await self.post())["hosts"][-1]["id"]
        data = task(launch={"host": h, "program": "shell", "cwd": str(self.root)})
        await self.assert_rejected_across_pause(h, "/api/tasks", data, 409)
        self.assertNotIn(data["id"], self.checks.store.snapshot["tasks"])
        await self.assert_terminal_count(0)

    async def assert_terminal_count(self, count):
        # The private listener remains available even while the gateway is paused.
        local = Endpoint.from_config({"socket": self.socket})
        self.assertEqual(len((await local.request("terminals"))["terminals"]), count)

    async def check_request(self):
        h = (await self.post())["hosts"][-1]["id"]
        data = task(launch={"host": h, "program": "shell", "cwd": str(self.root)})
        response = await self.client.post("/api/tasks", headers=self.headers, json=data)
        self.assertEqual(response.status, 200)
        entry = await response.json()
        check = {
            "action": "run",
            "version": entry["version"],
            "source": entry["targets"][0],
            "id": str(uuid.uuid4()),
            "name": "pause",
            "cwd": str(self.root),
            "command": "exec sleep 30",
            "remember": False,
        }
        return h, f"/api/tasks/{entry['id']}/checks", check

    def after_reservation(self, change):
        save = self.checks.save

        async def interrupt(*runs):
            await save(*runs)
            if runs[0]["state"] == "starting":
                await change()

        return patch.object(self.checks, "save", interrupt)

    async def interrupt_check(self, h, path, body, change):
        # Interrupt the first host reply before the gateway can act on it.
        send = Endpoint.request
        original = self.registry.ade[h]
        calls = []

        async def interrupt(endpoint, route, data=None, **query):
            result = await send(endpoint, route, data, **query)
            if endpoint is original:
                calls.append((route, data and data["action"]))
                if len(calls) == 1:
                    await change()
            return result

        with patch.object(Endpoint, "request", interrupt):
            response = await self.client.post(path, headers=self.headers, json=body)
        expected = "create" if body["action"] == "run" else None
        self.assertEqual(calls, [("terminals", expected)])
        return response

    async def test_check_pause_before_and_after_reservation(self):
        h, path, body = await self.check_request()
        await self.assert_rejected_across_pause(h, path, body, 409)
        self.assertNotIn(body["id"], self.checks.store.snapshot["checks"])
        with self.after_reservation(lambda: self.pause_and_resume(h)):
            response = await self.client.post(path, headers=self.headers, json=body)
        self.assertEqual((await response.json())["state"], "skipped")
        retry = await self.client.post(path, headers=self.headers, json=body)
        self.assertEqual(retry.status, 409)
        await self.assert_terminal_count(1)

    async def test_check_sent_before_pause_stays_unknown_and_never_replays(self):
        h, path, body = await self.check_request()
        response = await self.interrupt_check(
            h, path, body, lambda: self.pause_and_resume(h)
        )
        run = await response.json()
        self.assertEqual(run["state"], "unknown")
        self.assertNotIn("target", run)
        retry = await self.client.post(path, headers=self.headers, json=body)
        self.assertEqual(retry.status, 409)
        await self.assert_terminal_count(2)

    async def test_close_rechecks_only_the_chosen_host_before_destroy(self):
        h, path, body = await self.check_request()
        with self.after_reservation(
            lambda: self.post("rename", id="studio", label="Other")
        ):
            response = await self.client.post(path, headers=self.headers, json=body)
        self.assertEqual((await response.json())["state"], "running")
        close = {"action": "close", "id": body["id"]}
        await self.assert_rejected_across_pause(h, path, close, 409)
        response = await self.interrupt_check(
            h, path, close, lambda: self.post("disable", id=h)
        )
        self.assertEqual(response.status, 409)
        self.assertNotIn("closed", self.checks.store.snapshot["checks"][body["id"]])
        await self.assert_terminal_count(2)

    async def test_check_logout_after_dispatch_keeps_receipt_without_followup(self):
        h, path, body = await self.check_request()

        async def logout():
            server.sessions.clear()

        response = await self.interrupt_check(h, path, body, logout)
        self.assertEqual(response.status, 401)
        run = self.checks.store.snapshot["checks"][body["id"]]
        self.assertEqual(run["state"], "running")
        self.assertEqual(run["target"]["host"], h)

    async def test_mismatch_no_partial_host_and_no_code_replay(self):
        wrong = ("B" if self.code[0] == "A" else "A") + self.code[1:]
        await self.post(status=400, code=wrong)
        self.assert_not_paired()
        with patch.object(self.registry, "save", side_effect=OSError):
            await self.post(status=500)
        self.assert_not_paired()
        await self.post(status=400)

    async def test_changed_registry_and_expired_login_roll_back(self):
        original = link.exchange

        async def racing(client, data=None):
            result = await original(client, data)
            if data:
                await self.registry.update(
                    {
                        "action": "rename",
                        "id": "studio",
                        "label": "Home",
                        "revision": self.registry.revision,
                    }
                )
            return result

        with patch.object(link, "exchange", racing):
            await self.post(status=409)
        self.assert_not_paired()
        self.assertEqual(self.load().rows["studio"]["label"], "Home")
        self.code = await self.issue()
        with self.assertRaises(web.HTTPUnauthorized):
            await self.registry.pair(
                {
                    "label": "Build",
                    "url": self.url,
                    "code": self.code,
                    "action": "pair",
                    "revision": self.registry.revision,
                },
                iter([True, False]).__next__,
            )
        self.assert_not_paired()

    async def test_broken_stream_leaves_no_grant(self):
        with patch.object(Endpoint, "stream", side_effect=ConnectionError):
            await self.post(status=502)
        self.assert_not_paired()

    async def test_revoke_cuts_an_open_remote_stream_but_keeps_local_access(self):
        row = (await self.post())["hosts"][-1]
        peer = self.registry.ade[row["id"]]
        local = Endpoint.from_config({"socket": self.socket})
        async with (
            peer.stream("terminals/events") as remote_feed,
            local.stream("terminals/events") as local_feed,
        ):
            await asyncio.gather(remote_feed.receive_json(), local_feed.receive_json())
            closed = asyncio.create_task(remote_feed.receive())
            await remote.admin({}, self.host, {"revoke": True})
            await asyncio.wait_for(closed, 3)
            self.assertTrue(remote_feed.closed)
            self.assertFalse(local_feed.closed)
            self.assertEqual((await local.request("terminals"))["terminals"], [])
        # The remote listener may return a text/plain 401. Never expose this
        # as a browser login failure or treat it as a transient transport loss.
        with self.assertRaises(CredentialsRejected):
            await peer.request("terminals")
        h = row["id"]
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
        self.assert_not_paired()


class Serve(unittest.TestCase):
    def test_initial_setup_creates_only_a_user_service(self):
        with (
            tempfile.TemporaryDirectory(dir="/tmp") as tmp,
            patch.dict(os.environ, XDG_CONFIG_HOME=tmp),
            patch.object(remote, "listening", side_effect=[False, False, True]),
            patch.object(remote.subprocess, "check_output", return_value="not-found\n"),
            patch.object(remote.subprocess, "run") as run,
            redirect_stdout(io.StringIO()),
        ):
            run.return_value.stdout = "yes"
            root = Path(tmp)
            remote.ensure_service(root)
            unit = root / "systemd/user" / remote.SERVICE
            self.assertEqual(unit.read_text(), remote.service_unit(remote.ROOT))
            self.assertIn("-m ade.host --remote", unit.read_text())
            self.assertEqual(
                [c.args[0] for c in run.call_args_list[:2]],
                [
                    ["systemctl", "--user", "daemon-reload"],
                    ["systemctl", "--user", "enable", "--now", remote.SERVICE],
                ],
            )

    def test_conflicting_service_and_live_local_state_are_protected(self):
        with (
            tempfile.TemporaryDirectory(dir="/tmp") as tmp,
            patch.dict(os.environ, XDG_CONFIG_HOME=tmp),
            patch.object(remote.subprocess, "run") as run,
        ):
            root = Path(tmp)
            unit = root / "systemd/user" / remote.SERVICE
            unit.parent.mkdir(parents=True)
            unit.write_text("another service")
            with self.assertRaises(RuntimeError):
                remote.ensure_service(root)
            self.assertEqual(unit.read_text(), "another service")
            with (
                patch.object(remote, "listening", side_effect=[False, True]),
                self.assertRaisesRegex(RuntimeError, "planned restart"),
            ):
                remote.ensure_service(root)
            run.assert_not_called()

    def test_no_replacement_of_foreground_background_or_funnel(self):
        url = "https://host.example.ts.net:8443"
        target = "unix:/tmp/example/remote.sock"
        serve = {
            "TCP": {"8443": {"HTTPS": True}},
            "Web": {url[8:]: {"Handlers": {"/": {"Proxy": target}}}},
        }
        self.assertTrue(remote.serve_needed({}, url, target))
        self.assertFalse(remote.serve_needed(serve, url, target))
        for other in (
            {"Foreground": {"abc": serve}},
            {"TCP": serve["TCP"]},
            {**serve, "AllowFunnel": {url[8:]: True}},
        ):
            with self.assertRaises(RuntimeError):
                remote.serve_needed(other, url, target)
        with self.assertRaises(RuntimeError):
            remote.serve_needed(serve, url, "unix:/other")

    def test_tailscale_peer_must_match_exactly(self):
        with patch.object(
            tailnet,
            "status",
            return_value={"Peer": {"a": {"DNSName": "node.example.ts.net."}}},
        ):
            self.assertTrue(tailnet.is_peer("https://node.example.ts.net:8443"))
            for host in (
                "node.example.ts.net",
                "other.example.ts.net:8443",
                "node.example.ts.net.invalid:8443",
            ):
                self.assertFalse(tailnet.is_peer("https://" + host))
