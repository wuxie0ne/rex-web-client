"""Workflow and boundary checks across a real gateway, ADE host and disposable hc."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from contextlib import AsyncExitStack
from pathlib import Path
from unittest.mock import patch

from aiohttp import (
    ClientSession,
    UnixConnector,
    WSMsgType,
    WSServerHandshakeError,
)

from tests.ade_fixture import host_at, studio_config
from tests.gateway import ROOT
from tests.git_fixture import repository
from tests.hc_client import HcClient
from tests.hc_fixture import isolated_hc
from tests.host_client import HostClient, HostError
from tests.task_fixture import task
from tests.web_client import signed_in_client


def key():
    return str(uuid.uuid4())


class HostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.socket = self.root / "host.sock"

    async def test_host_git_follows_selected_directory_even_in_hook_environment(self):
        first, second = self.root / "one", self.root / "two"
        for path in (first, second):
            await asyncio.to_thread(repository, path)
        with patch.dict(
            os.environ, GIT_DIR=str(first / ".git"), GIT_WORK_TREE=str(first)
        ):
            async with host_at(self.root, self.root / "absent") as sock:
                host = HostClient(sock)
                result = await host.request("files/task-repo", path=str(second))
        self.assertEqual(result["root"], str(second))

    async def test_socket_liveness_and_token(self):
        async with host_at(self.root, self.root / "absent", token="Bearer " + "x" * 32):
            self.assertTrue(self.socket.is_socket())
            self.assertEqual(self.socket.stat().st_mode & 0o777, 0o600)
            async with ClientSession(connector=UnixConnector(self.socket)) as c:
                for path in ("agents", "terminals", "files/tree"):
                    async with c.get("http://localhost/v1/" + path) as res:
                        self.assertEqual(res.status, 401)
            token = self.root / "credentials"
            token.write_text("x" * 32)
            token.chmod(0o600)
            endpoint = HostClient(self.socket, token)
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
        client, headers = await signed_in_client(
            self, self.root, studio_config(self.socket)
        )
        self.assertEqual(
            (await client.get("/api/local/sessions", headers=headers)).status, 404
        )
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

    @unittest.skipUnless(shutil.which("openssl"), "requires local TLS fixture")
    async def test_https_host_token_rotation_and_event_stream(self):
        from tests.https_e2e import tls_fixture

        hc = await self.enterAsyncContext(isolated_hc())
        folder = self.root / "remote"
        credentials = self.root / "token"
        credentials.write_text("x" * 32)
        credentials.chmod(0o600)
        socket = await self.enterAsyncContext(
            host_at(folder, hc, token="Bearer " + "x" * 32)
        )
        url, peers = await self.enterAsyncContext(tls_fixture(self.root, socket))
        config = {"ade_hosts": {"remote": {"url": url, "token_file": str(credentials)}}}
        client, headers = await signed_in_client(
            self, folder / "web", config, ca=self.root / "cert.pem"
        )

        agents = "/api/ade/remote/agents"
        async with client.get(agents, headers=headers) as response:
            self.assertEqual((await response.json())["profiles"], ["Echo"])
        (connection,) = peers
        async with client.get("/api/remote/sessions", headers=headers) as response:
            self.assertEqual(await response.json(), [])
        self.assertEqual(peers, {connection})
        credentials.write_text("y" * 32)
        async with client.get(agents, headers=headers) as denied:
            self.assertEqual(denied.status, 502)
            self.assertEqual(denied.headers.get("X-ADE-Error"), "credentials")
        credentials.write_text("x" * 32)
        async with (
            asyncio.timeout(6),
            client.ws_connect("/api/remote/events", headers=headers) as events,
        ):
            self.assertEqual((await events.receive_json())["tree"], [])
            async with client.post(
                "/api/remote/sessions",
                headers=headers,
                json={"action": "create", "key": key()},
            ) as res:
                shell = await res.json()
            while not (changed := (await events.receive_json())["tree"]):
                pass
            self.assertEqual(changed[0]["session_id"], shell["session_id"])
        params = {k: shell[k] for k in ("session_id", "block_id")}
        async with client.ws_connect(
            "/api/remote/terminal", headers=headers, params=params
        ) as terminal:
            self.assertEqual((await terminal.receive_json())["type"], "resize")
        credentials.write_text("y" * 32)
        async with client.ws_connect(
            "/api/remote/terminal", headers=headers, params=params
        ) as terminal:
            self.assertEqual((await terminal.receive()).type, WSMsgType.CLOSE)
            self.assertEqual(terminal.close_code, 4403)


class HostIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.hc = await self.enterAsyncContext(isolated_hc())
        self.sock = await self.enterAsyncContext(host_at(self.root, self.hc))
        self.client, self.headers = await signed_in_client(
            self, self.root / "web", studio_config(self.sock)
        )
        self.endpoint = HostClient(self.sock)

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
        config = self.root / "config.json"
        for sock, expected, status in (
            (self.sock, b"herdr-core", 0),
            (self.root / "absent", b"unavailable", 1),
        ):
            config.write_text(json.dumps(studio_config(sock)))
            proc = await asyncio.create_subprocess_exec(
                ROOT / "dist/portico",
                "doctor",
                "--config",
                config,
                "--state-dir",
                self.root / "web",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            output, _ = await proc.communicate()
            self.assertEqual(proc.returncode, status)
            self.assertIn(expected, output)
            self.assertNotIn(os.fsencode(self.root), output)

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
                endpoint = HostClient(socket)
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
            # Server shutdown can close the transport directly before a
            # WebSocket "going away" frame reaches the client.
            for code in await asyncio.wait_for(readers, 3):
                self.assertIn(code, (1001, 1006))
        self.assertFalse(pending.exists())

    async def test_host_restart_and_ambiguous_launch(self):
        data = {"action": "create", "key": key(), "label": "Recover"}
        state = self.root / "aux"
        async with host_at(state, self.hc) as sock:
            endpoint = HostClient(sock)
            # Drop the response without reading the new terminal ID. The
            # same idempotency key must recover it after server restart.
            async with endpoint.connection() as c:
                response = await c.post("/v1/terminals", json=data)
                self.assertEqual(response.status, 200)
                response.close()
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
        async with (
            self.endpoint.connection() as c,
            c.get(f"/v1/terminals/{tid}/capture") as old,
        ):
            self.assertEqual(old.status, 404)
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

    async def test_initial_write_requires_exact_target_and_complete_paint(self):
        item = await self.request("studio/sessions", {"action": "create", "key": key()})
        ref = {k: item[k] for k in ("session_id", "block_id")}
        with self.assertRaises(WSServerHandshakeError) as denied:
            await self.client.ws_connect(
                "/api/studio/terminal",
                headers=self.headers,
                params=ref | {"block_id": key()},
            )
        self.assertEqual(denied.exception.status, 400)
        async with (
            asyncio.timeout(5),
            self.client.ws_connect(
                "/api/studio/terminal",
                headers=self.headers,
                params=ref,
            ) as ws,
        ):
            self.assertEqual((await ws.receive_json())["type"], "resize")
            self.assertTrue((await ws.receive_bytes()).startswith(b"V"))
            async for frame in ws:
                if frame.type == WSMsgType.TEXT:
                    ready = frame.json()
                    self.assertEqual(ready["type"], "ready")
                    self.assertIs(ready["writable"], True)
                    self.assertIs(ready["local_input"], True)
                    self.assertEqual(ready["owner"], "free")
                    break
            else:
                self.fail("No ready message")

    async def test_legacy_access_rejected_and_logout(self):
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
                    self.assertTrue(msg.json()["writable"])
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
        await self.request("logout", {}, 204)
        async with asyncio.timeout(4):
            async for _ in ws:
                pass
        self.assertTrue(ws.closed)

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
