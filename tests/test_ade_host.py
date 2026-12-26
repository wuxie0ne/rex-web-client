"""Workflow and boundary checks across a real gateway, ADE host and disposable hc."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from contextlib import AsyncExitStack, closing
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientError, ClientSession, UnixConnector, WSMsgType, web

import doctor
import server
import worktrees
from ade.endpoint import Endpoint, HostError
from ade.hc import HcClient
from ade.host import bind_socket
from ade.settings import child_environment, read_token
from machines import Machines
from tests.ade_fixture import ade_registry, host_at
from tests.git_fixture import repository
from tests.hc_fixture import isolated_hc
from tests.test_tasks import task
from tests.web_client import signed_in_client


def key():
    return str(uuid.uuid4())


class HostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.socket = self.root / "host.sock"

    def test_child_environment_only_filters_service_venv(self):
        venv = str(Path(__file__).resolve().parents[1] / ".venv")
        with patch.dict(os.environ, VIRTUAL_ENV=venv, PATH=f"/bin:{venv}/bin:/other"):
            env = child_environment()
            self.assertNotIn("VIRTUAL_ENV", env)
            self.assertEqual(env["PATH"], "/bin:/other")
            self.assertEqual(os.environ["VIRTUAL_ENV"], venv)
        with patch.dict(os.environ, VIRTUAL_ENV="/custom", PATH="/custom/bin:/bin"):
            self.assertEqual(child_environment(), dict(os.environ))

    async def test_host_git_follows_selected_directory_even_in_hook_environment(self):
        first, second = self.root / "one", self.root / "two"
        for path in (first, second):
            await asyncio.to_thread(repository, path)
        with patch.dict(
            os.environ, GIT_DIR=str(first / ".git"), GIT_WORK_TREE=str(first)
        ):
            result = await worktrees.repository(second)
        self.assertEqual(result["root"], str(second))

    def test_operator_only_and_no_credentials_in_registry(self):
        token = self.root / "credentials"
        token.write_text("x" * 32)
        token.chmod(0o644)
        with self.assertRaises(ValueError):
            read_token(token)
        token.chmod(0o600)
        self.assertEqual(read_token(token), "Bearer " + "x" * 32)
        for bad in (
            {"url": "https://host.invalid"},
            {"socket": "relative"},
            {"url": "http://host.invalid", "token_file": str(token)},
            {"url": "https://host.invalid/path", "token_file": str(token)},
            {"socket": str(self.socket), "url": "https://host.invalid"},
        ):
            with self.assertRaises(ValueError):
                Endpoint.from_config(bad)
        state = self.root / "web.json"
        endpoint = {"url": "https://host.invalid", "token_file": str(token)}
        hosts = Machines({"ade_hosts": {"arm": endpoint}}, state)
        self.assertTrue(hosts.available("arm"))
        self.assertTrue(hosts.available("local"))
        hosts.save(hosts.rows)
        for body in (json.dumps(hosts.view()), state.read_text()):
            self.assertNotIn("host.invalid", body)
            self.assertNotIn("credentials", body)
        self.assertFalse(Machines({}, state).available("arm"))
        with self.assertRaises(ValueError):
            Machines({"ade_hosts": {"local": endpoint}}, state)

    async def test_socket_liveness_and_token(self):
        with closing(bind_socket(self.socket)):
            self.assertEqual(self.socket.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(SystemExit):
                bind_socket(self.socket)
        with closing(bind_socket(self.socket)):
            self.assertTrue(self.socket.is_socket())
        self.socket.unlink()
        async with host_at(self.root, self.root / "absent", token="Bearer " + "x" * 32):
            async with ClientSession(connector=UnixConnector(self.socket)) as c:
                for path in ("agents", "terminals", "files/tree"):
                    async with c.get("http://localhost/v1/" + path) as res:
                        self.assertEqual(res.status, 401)
            token = self.root / "credentials"
            token.write_text("x" * 32)
            token.chmod(0o600)
            endpoint = Endpoint.from_config(
                {"socket": str(self.socket), "token_file": str(token)}
            )
            self.assertEqual((await endpoint.request("agents"))["profiles"], ["Echo"])
            with self.assertRaises(HostError) as exc:
                await endpoint.request("terminals")
            self.assertEqual(exc.exception.status, 503)
            agent = await endpoint.request(
                "agents",
                {
                    "action": "create",
                    "profile": "Echo",
                    "cwd": str(self.root),
                    "key": key(),
                },
            )
            self.assertIn("id", agent)
        async with (
            host_at(self.root, self.root / "absent"),
            ClientSession(connector=UnixConnector(self.socket)) as c,
            c.get(
                "http://localhost/v1/agents",
                headers={"Authorization": "Bearer " + "x" * 32},
            ) as res,
        ):
            self.assertEqual(res.status, 401)

    async def test_browser_auth_origin_and_no_local_fallback(self):
        registry = ade_registry(self.root, self.socket)
        self.assertIsNone(registry.local)
        self.assertFalse(registry.available("local"))
        with self.assertRaises(web.HTTPGone):
            await registry.path("studio")
        client, headers = await signed_in_client(self, registry)
        path = "/api/ade/studio/agents"
        for method, missing, status in (
            ("GET", "Cookie", 401),
            ("POST", "Origin", 403),
        ):
            res = await client.request(
                method, path, headers={k: v for k, v in headers.items() if k != missing}
            )
            self.assertEqual(res.status, status)
        marker = self.root / "local-only"
        marker.write_text("private")
        for action in ("tree", "preview", "git-status", "task-repo"):
            res = await client.get(
                "/api/studio/files/" + action,
                headers=headers,
                params={"path": str(marker)},
            )
            self.assertEqual(res.status, 502)
            self.assertNotIn("private", await res.text())
        res = await client.post(
            "/api/studio/files/delete",
            headers=headers,
            params={"path": str(marker)},
            json={"confirm": str(marker), "permanent": True},
        )
        self.assertEqual(res.status, 502)
        self.assertEqual(marker.read_text(), "private")
        self.assertEqual(
            (await client.get("/api/studio/sessions/write", headers=headers)).status,
            404,
        )


class HostIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.hc = await self.enterAsyncContext(isolated_hc())
        self.sock = await self.enterAsyncContext(host_at(self.root, self.hc))
        self.registry = ade_registry(self.root, self.sock)
        self.endpoint = self.registry.ade["studio"]
        self.client, self.headers = await signed_in_client(self, self.registry)

    async def test_agent_poll_skips_only_the_known_transcript(self):
        path = "ade/studio/agents"
        create = {
            "action": "create",
            "key": key(),
            "profile": "Echo",
            "cwd": str(self.root),
        }
        agent = (await self.request(path, create))["id"]
        async with asyncio.timeout(5):
            snapshot = await self.request(path, id=agent)
            while snapshot["agents"][0]["state"] != "idle":
                snapshot = await self.request(
                    path, id=agent, since=snapshot["revision"]
                )
        self.assertTrue(snapshot["capabilities"]["conditional_detail"])
        revision = snapshot["agents"][0]["revision"]
        other = (await self.request(path, create | {"key": key()}))["id"]
        unchanged = await self.request(
            path, id=agent, since=snapshot["revision"], detail_since=revision
        )
        self.assertIsNone(unchanged["detail"])
        self.assertEqual({row["id"] for row in unchanged["agents"]}, {agent, other})
        self.assertEqual(
            (await self.request(path, id=other, detail_since=revision))["detail"]["id"],
            other,
        )
        await self.request(
            path,
            {"action": "prompt", "key": key(), "id": agent, "turn": 0, "text": "hello"},
        )
        changed = await self.request(path, id=agent, detail_since=revision)
        self.assertEqual(changed["detail"]["messages"][0]["text"], "hello")

    async def test_large_preview_compression_on_each_network_leg(self):
        path = self.root / "preview.txt"
        path.write_text("中文 preview\n" * 1024)
        async with self.endpoint.connection() as client:
            for link, route, headers in (
                (client, "/v1/files/preview", {}),
                (self.client, "/api/studio/files/preview", self.headers),
            ):
                for encoding in ("gzip", "identity"):
                    response = await link.get(
                        route,
                        params={"path": str(path)},
                        headers={**headers, "Accept-Encoding": encoding},
                    )
                    self.assertEqual(response.status, 200)
                    self.assertEqual(
                        response.headers.get("Content-Encoding", "identity"), encoding
                    )
                    if encoding == "gzip":
                        self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertEqual((await response.json())["text"], path.read_text())

    async def test_independent_diagnostics_use_only_private_api(self):
        with (
            patch("doctor.Rex", side_effect=AssertionError),
            patch("builtins.print") as log,
        ):
            await doctor.main(self.registry)
            self.assertIn("herdr-core", str(log.call_args))
            offline = ade_registry(self.root, self.root / "absent")
            with self.assertRaises(SystemExit):
                await doctor.main(offline)
            self.assertIn("unavailable", str(log.call_args))
            self.assertNotIn(str(self.root), str(log.call_args_list))

    async def request(self, path, /, data=None, expect=200, **query):
        async with self.client.request(
            "POST" if data is not None else "GET",
            "/api/" + path,
            headers=self.headers,
            params=query,
            json=data,
        ) as res:
            self.assertEqual(res.status, expect)
            if res.status == 200:
                if res.content_type == "application/json":
                    return await res.json()
                return await res.read()

    @unittest.skipUnless(shutil.which("openssl"), "requires local TLS fixture")
    async def test_https_host_token_rotation_and_event_stream(self):
        from tests.https_e2e import tls_fixture

        folder = self.root / "remote"
        credentials = self.root / "token"
        credentials.write_text("x" * 32)
        credentials.chmod(0o600)
        async with (
            host_at(folder, self.hc, token=read_token(credentials)) as socket,
            tls_fixture(self.root, socket) as (url, peers),
        ):
            config = {"url": url, "token_file": str(credentials)}
            registry = Machines(
                {"rex_local": False, "ade_hosts": {"remote": config}},
                folder / "machines.json",
            )
            client, _ = await signed_in_client(self, registry)
            endpoint = registry.ade["remote"]
            self.assertEqual((await endpoint.request("agents"))["profiles"], ["Echo"])
            (connection,) = peers
            self.assertEqual((await endpoint.request("terminals"))["terminals"], [])
            self.assertEqual(peers, {connection})
            credentials.write_text("y" * 32)
            with self.assertRaises(ClientError):
                await endpoint.request("agents")
            credentials.write_text("x" * 32)
            async with endpoint.stream("terminals/events") as events:
                self.assertEqual((await events.receive_json())["terminals"], [])
                shell = await endpoint.request(
                    "terminals", {"action": "create", "key": key()}
                )
                changed = await asyncio.wait_for(events.receive_json(), timeout=5)
                self.assertEqual(changed["terminals"][0]["id"], shell["id"])
            async with endpoint.stream(
                f"terminals/{shell['id']}/stream", compress=True
            ) as terminal:
                self.assertEqual(terminal.compress, 15)
                self.assertEqual((await terminal.receive_json())["type"], "resize")
            credentials.write_text("y" * 32)
            with self.assertRaises(ClientError):
                await endpoint.request("agents")
            with self.assertRaises(ClientError):
                async with endpoint.stream("terminals/events"):
                    self.fail("A stale token cannot open a new event stream")
            await client.close()
            self.assertTrue(endpoint.connector.closed)

    async def test_identity_keys_order_and_delete(self):
        async with HcClient(self.hc) as raw:
            foreign = await raw.call(
                "terminal.run", no_parent=True, labels={"ade.id": key()}
            )
        create = {
            "action": "create",
            "label": "one",
            "key": key(),
            "cwd": str(self.root),
        }
        a, replay = await asyncio.gather(
            *(self.request("studio/sessions", create) for _ in range(2))
        )
        self.assertEqual(a, replay)
        self.assertTrue(a["cwd_verified"])
        await self.request("studio/sessions", {**create, "label": "changed"}, 409)
        b = await self.request("studio/sessions", {"action": "create", "key": key()})
        await self.request(
            "studio/sessions",
            {
                "action": "move",
                "session_id": b["session_id"],
                "before_session_id": a["session_id"],
            },
        )
        rows = await self.request("studio/sessions")
        self.assertEqual(
            [r["session_id"] for r in rows], [b["session_id"], a["session_id"]]
        )
        await self.request(
            "studio/cwd", expect=400, session_id=a["session_id"], block_id=b["block_id"]
        )
        await self.request(
            "studio/cwd",
            expect=404,
            session_id="term:" + foreign["labels"]["ade.id"],
            block_id=foreign["labels"]["ade.id"],
        )
        self.assertEqual(
            (
                await self.request(
                    "studio/cwd", session_id=b["session_id"], block_id=b["block_id"]
                )
            )["cwd"],
            str(self.hc.parent),
        )
        await self.request(
            "studio/sessions",
            {
                "action": "rename",
                "expected": "one",
                "session_id": a["session_id"],
                "label": "two",
            },
        )
        close = {
            "action": "destroy",
            "expected": "one",
            "session_id": a["session_id"],
            "confirm": "one",
        }
        await self.request("studio/sessions", close, 409)
        await self.request("studio/sessions", {**close, "expected": "two"}, 400)
        await self.request(
            "studio/sessions", {**close, "expected": "two", "confirm": "two"}
        )
        await self.request("studio/sessions", create, 409)
        self.assertEqual(len(await self.request("studio/sessions")), 1)

    async def test_host_shutdown_closes_feeds_and_aborts_uncommitted_uploads(self):
        async def drain(ws):
            async for _ in ws:
                pass
            return ws.close_code

        folder = self.root / "second"
        pending = folder / "pending.txt"
        async with AsyncExitStack() as clients:
            async with host_at(folder, self.hc) as socket:
                endpoint = Endpoint.from_config({"socket": str(socket)})
                feed = await clients.enter_async_context(
                    endpoint.stream("terminals/events")
                )
                await feed.receive_json()
                upload = await clients.enter_async_context(
                    endpoint.stream("files/write")
                )
                await upload.send_json(
                    {"action": "upload", "size": 32, "path": str(pending)}
                )
                self.assertEqual((await upload.receive_json())["received"], 0)
                readers = asyncio.gather(drain(feed), drain(upload))
            self.assertEqual(await asyncio.wait_for(readers, 3), [1001, 1001])
        self.assertFalse(pending.exists())

    async def test_host_restart_and_ambiguous_launch(self):
        data = {"action": "create", "key": key(), "label": "Recover"}
        saved = HcClient.call

        async def lose_ack(hc, method, **args):
            result = await saved(hc, method, **args)
            if method == "terminal.run":
                raise ConnectionError()
            return result

        state = self.root / "aux"
        async with host_at(state, self.hc) as sock:
            endpoint = Endpoint.from_config({"socket": str(sock)})
            with patch.object(HcClient, "call", lose_ack), self.assertRaises(HostError):
                await endpoint.request("terminals", data)
        async with host_at(state, self.hc):
            recovered = await endpoint.request("terminals", data)
            self.assertEqual(len((await endpoint.request("terminals"))["terminals"]), 1)
            self.assertEqual(recovered["label"], "Recover")
            self.assertEqual(await self.request("studio/sessions"), [])
            await self.request(
                "studio/cwd",
                expect=404,
                session_id="term:" + recovered["id"],
                block_id=recovered["id"],
            )

    async def test_overview_response_cannot_outlive_login(self):
        original = Endpoint.request

        async def delayed(endpoint, *args, **kwargs):
            result = await original(endpoint, *args, **kwargs)
            server.revoke("ok")
            return result

        with patch.object(Endpoint, "request", delayed):
            await self.request("studio/overview", expect=401)

    async def test_capture_is_passive_for_live_mouse_tuis(self):
        # A positive hc history limit can scroll a full-screen application
        # even with no browser input stream. Record a count, never the input.
        program = r"""
import os, select, tty
tty.setraw(0)
os.write(1, b"\x1b[?1049h\x1b[?1000h\x1b[?1006hMouse active")
size = 0
while True:
    if select.select([0], [], [], .02)[0]:
        size += len(os.read(0, 4096))
    elif os.path.exists('finish'):
        break
os.write(1, b"\x1b[?1006l\x1b[?1000l\x1b[?1049l")
os.write(1, b"first result\r\n" + b"line\r\n" * 300)
os.write(1, f"input bytes {size}".encode())
"""
        item = await self.endpoint.request(
            "terminals",
            {
                "action": "create",
                "key": key(),
                "cwd": str(self.root),
                "argv": [sys.executable, "-I", "-c", program],
            },
        )
        tid = item["id"]
        ref = {"session_id": "term:" + tid, "block_id": tid}
        url = "/api/studio/terminal/capture"
        async with asyncio.timeout(5):
            while True:
                sample = await self.endpoint.request(f"terminals/{tid}/snapshot")
                if "Mouse active" in sample["text"]:
                    break
                await asyncio.sleep(0.01)
        # An older gateway can still request the original host route.
        self.assertEqual(
            await self.endpoint.request(f"terminals/{tid}/capture"), sample
        )
        async with self.client.get(url, headers=self.headers, params=ref) as res:
            self.assertEqual(res.headers["X-Capture-Scope"], "screen")
            self.assertEqual(res.headers["X-Capture-Complete"], "0")
            self.assertIn(b"Mouse active", await res.read())
        (self.root / "finish").touch()
        async with asyncio.timeout(5):
            while (await self.endpoint.request("terminals"))["terminals"][0]["live"]:
                await asyncio.sleep(0.02)
        async with self.client.get(url, headers=self.headers, params=ref) as res:
            self.assertEqual(res.headers["X-Capture-Scope"], "history")
            body = await res.read()
            self.assertIn(b"first result", body)
            self.assertIn(b"input bytes 0", body)

    async def test_old_host_capture_is_only_available_after_exit(self):
        tid = key()
        ref = {"session_id": "term:" + tid, "block_id": tid}
        row = {"id": tid, "live": True}
        calls = []

        async def legacy(endpoint, path):
            calls.append(path)
            if path == "terminals":
                return {"terminals": [row]}
            if path.endswith("/snapshot"):
                raise HostError(404, "Not Found")
            self.assertEqual(path, f"terminals/{tid}/capture")
            return {"text": "done", "complete": True}

        with patch.object(Endpoint, "request", legacy):
            await self.request("studio/terminal/capture", expect=501, **ref)
            self.assertEqual(calls, [f"terminals/{tid}/snapshot", "terminals"])
            row["live"] = False
            self.assertEqual(
                await self.request("studio/terminal/capture", **ref), b"done"
            )

    async def test_stream_route_404_does_not_mean_exit(self):
        item = await self.request("studio/sessions", {"action": "create", "key": key()})
        ref = {k: item[k] for k in ("session_id", "block_id")}
        # Only the stream route is unavailable. The same host still lists
        # this terminal, so close for a retry without emitting an exit event.
        with patch.object(
            Endpoint, "stream", return_value=self.endpoint.stream("absent")
        ):
            async with (
                asyncio.timeout(4),
                self.client.ws_connect(
                    "/api/studio/terminal", headers=self.headers, params=ref
                ) as ws,
            ):
                self.assertEqual((await ws.receive()).type, WSMsgType.CLOSE)

    async def test_initial_write_requires_exact_target_and_complete_paint(self):
        item = await self.request("studio/sessions", {"action": "create", "key": key()})
        ref = {k: item[k] for k in ("session_id", "block_id")}
        for query, writable, local in (
            ({"write": key()}, False, False),
            ({"write": ref["block_id"]}, True, False),
            ({"local_input": "0"}, False, False),
            ({"local_input": "1"}, True, True),
        ):
            async with (
                asyncio.timeout(5),
                self.client.ws_connect(
                    "/api/studio/terminal",
                    headers=self.headers,
                    params=ref | query,
                ) as ws,
            ):
                self.assertEqual((await ws.receive_json())["type"], "resize")
                self.assertTrue((await ws.receive_bytes()).startswith(b"V"))
                async for frame in ws:
                    if frame.type == WSMsgType.TEXT:
                        ready = frame.json()
                        self.assertEqual(ready["type"], "ready")
                        self.assertIs(ready["writable"], writable)
                        self.assertIs(ready.get("local_input", False), local)
                        self.assertEqual(ready["owner"], "free")
                        break
                else:
                    self.fail("No ready message")

    async def test_access_bound_to_original_target_and_logout(self):
        item = await self.request("studio/sessions", {"action": "create", "key": key()})
        ref = {k: item[k] for k in ("session_id", "block_id")}
        ws = await self.client.ws_connect(
            "/api/studio/terminal", headers=self.headers, params=ref
        )
        async with asyncio.timeout(6):
            while True:
                msg = await ws.receive()
                if msg.type == WSMsgType.BINARY:
                    continue
                if msg.json()["type"] == "ready":
                    self.assertFalse(msg.json()["writable"])
                    break
            await ws.send_json(
                {
                    "type": "access",
                    "epoch": 0,
                    "enabled": True,
                    "target": {**ref, "host": "other"},
                }
            )
            self.assertEqual((await ws.receive()).type, WSMsgType.CLOSE)
        await ws.close()
        ws = await self.client.ws_connect(
            "/api/studio/terminal", headers=self.headers, params=ref
        )
        self.assertEqual((await ws.receive_json())["type"], "resize")
        server.revoke("ok")
        async with asyncio.timeout(4):
            async for _ in ws:
                pass
        self.assertTrue(ws.closed)

    async def test_old_overview_and_queued_event_cannot_lose_new_check(self):
        launch = {"host": "studio", "program": "shell", "cwd": str(self.root)}
        entry = await self.request("tasks", task(launch=launch))
        route = "tasks/" + entry["id"] + "/checks"
        body = {
            "action": "run",
            "version": entry["version"],
            "id": key(),
            "name": "stale",
            "source": entry["targets"][0],
            "cwd": str(self.root),
            "command": "while ! test -f finished; do sleep 0.05; done; exit 3",
            "remember": False,
        }
        before = asyncio.get_running_loop().create_future()
        release = asyncio.Event()
        original = Endpoint.request

        async def delayed(endpoint, path, body=None, **query):
            data = await original(endpoint, path, body, **query)
            if path == "terminals" and body is None and not before.done():
                before.set_result(data)
                await release.wait()
            return data

        async with asyncio.timeout(8):
            with patch.object(Endpoint, "request", delayed):
                old = asyncio.create_task(self.request("studio/overview"))
                payload = await before
                try:
                    result = await self.request(route, body)
                finally:
                    release.set()
                    await old
            self.assertEqual(result["state"], "running")
            checks = self.client.server.app[server.task_checks.CHECKS]
            await server.ade_snapshot(checks, "studio", self.endpoint, payload)
            self.assertEqual(
                (await self.request("tasks"))["checks"][body["id"]]["state"], "running"
            )
            (self.root / "finished").touch()
            while result["state"] == "running":
                await self.request("studio/overview")
                result = (await self.request("tasks"))["checks"][body["id"]]
                await asyncio.sleep(0.03)
            self.assertEqual(result["exit_code"], 3)

    async def test_remote_git_check_and_file_boundaries(self):
        repo = self.root / "repo"
        repository(repo)
        file = str(repo / "app.py")
        meta = await self.request("studio/files/preview", path=file)
        body = {"base": meta["version"], "text": "third\n"}
        await self.request("studio/files/save", body, path=file)
        await self.request("studio/files/save", body, 409, path=file)
        diff = await self.request(
            "studio/files/git-diff", path=str(repo), file="app.py"
        )
        self.assertIn("+third", diff["diff"])
        dest = str(repo / "upload")
        data = os.urandom(262160)
        ws = await self.client.ws_connect(
            "/api/studio/files/write", headers=self.headers
        )
        await ws.send_json({"action": "upload", "path": dest, "size": len(data)})
        for i in range(0, len(data), 262144):
            self.assertEqual((await ws.receive_json())["received"], i)
            await ws.send_bytes(data[i : i + 262144])
        self.assertEqual((await ws.receive_json())["received"], len(data))
        await ws.send_str("commit")
        self.assertTrue((await ws.receive_json())["done"])
        await ws.close()
        self.assertEqual(await self.request("studio/files/download", path=dest), data)
        info = await self.request("studio/files/task-repo", path=str(repo))
        launch = {
            "host": "studio",
            "program": "shell",
            "cwd": str(repo),
            "branch": "test",
            "base": info["base"],
        }
        created = await self.request("tasks", task(launch=launch))
        run = created["launches"][0]
        self.assertEqual(run["state"], "ready")
        self.assertEqual((Path(run["cwd"]) / "app.py").read_text(), "value = 1\n")
        route = "tasks/" + created["id"] + "/checks"
        body = {
            "action": "run",
            "version": created["version"],
            "id": key(),
            "name": "check",
            "source": created["targets"][0],
            "cwd": run["cwd"],
            "command": "echo checked; exit 3",
            "remember": False,
        }
        check = await self.request(route, body)
        await self.request(route, body, 409)
        async with asyncio.timeout(5):
            while check["state"] == "running":
                await self.request("studio/overview")
                check = (await self.request("tasks"))["checks"][body["id"]]
                if check["state"] == "running":
                    await asyncio.sleep(0.04)
        self.assertEqual(check["exit_code"], 3)
        self.assertNotIn("command", check)
        capture = await self.request(
            "studio/terminal/capture",
            session_id=check["target"]["session_id"],
            block_id=check["target"]["block_id"],
        )
        self.assertIn(b"checked", capture)
        await self.request(route, {"action": "close", "id": check["id"]})
        self.assertEqual(len(await self.request("studio/sessions")), 1)
