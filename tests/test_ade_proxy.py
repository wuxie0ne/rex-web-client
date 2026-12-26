"""Exercise the disk gateway with a private Unix socket and a loopback browser."""

import asyncio
import gzip
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientPayloadError, UnixConnector, web
from aiohttp.test_utils import TestClient, TestServer

from ade import proxy, selection
from ade.endpoint import Endpoint
from browser_session import AUTHORIZED


class ProxyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.allowed = True
        self.started = asyncio.Event()
        self.headers_checked = asyncio.Event()
        self.resume = asyncio.Event()

        async def serve(request):
            return await self.reply(request)

        host = web.Application()

        async def write(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await self.receive_upload(ws)
            return ws

        host.router.add_get("/v1/files/write", write)
        host.router.add_route("*", "/v1/files/{action}", serve)
        runner = web.AppRunner(host, access_log=None, shutdown_timeout=1)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        socket = self.root / "host.sock"
        await web.UnixSite(runner, str(socket)).start()
        with patch(
            "ade.endpoint._connector",
            side_effect=lambda path: UnixConnector(path=path, limit=1),
        ):
            endpoint = Endpoint.from_config({"socket": str(socket)}).pooled()
        self.addAsyncCleanup(endpoint.close)
        self.remote = self.enterContext(
            patch.object(selection, "_lookup", return_value=endpoint)
        )

        def authorized():
            if self.started.is_set():
                self.headers_checked.set()
            return self.allowed

        async def forward(request):
            request[AUTHORIZED] = authorized
            return await proxy.forward(request, endpoint, request.match_info["action"])

        async def upload(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await proxy.write(ws, endpoint, authorized)
            await ws.close()
            return ws

        app = web.Application()
        app.router.add_get("/write", upload)
        app.router.add_route("*", "/{action}", forward)
        self.client = await self.enterAsyncContext(TestClient(TestServer(app)))
        self.addCleanup(self.resume.set)

    async def test_pool_wait_is_bounded_before_forwarding(self):
        seen = []

        async def waiting(request):
            seen.append(request.path)
            self.started.set()
            await self.resume.wait()
            return web.json_response({})

        self.reply = waiting
        async with asyncio.timeout(3):
            occupied = asyncio.create_task(self.client.get("/tree"))
            try:
                await self.started.wait()
                with patch.object(proxy, "_CONNECT_TIMEOUT", 0.05):
                    blocked = await self.client.post("/save", json={})
                    self.assertEqual(blocked.status, 502)
            finally:
                self.resume.set()
                self.assertEqual((await occupied).status, 200)
            self.assertEqual(seen, ["/v1/files/tree"])

    async def test_compressed_and_plain_downloads_preserve_exact_bytes(self):
        raw = b"abc " * 30000

        async def reply(request):
            self.assertEqual(request.headers["Accept-Encoding"], "identity")
            if request.query["path"] == "/file":
                return web.Response(body=raw)
            return web.Response(
                body=gzip.compress(raw), headers={"Content-Encoding": "gzip"}
            )

        self.reply = reply
        for name, size in (("/file", len(raw)), ("/压缩", None)):
            async with self.client.get("/download", params={"path": name}) as res:
                self.assertEqual(res.status, 200)
                self.assertEqual(res.content_length, size)
                self.assertNotIn("Content-Encoding", res.headers)
                self.assertEqual(await res.read(), raw)

    async def test_unexpected_login_page_never_becomes_a_file_or_metadata(self):
        async def reply(request):
            return web.Response(text="<html>login</html>", content_type="text/html")

        self.reply = reply
        for path in ("/download", "/preview"):
            async with self.client.get(path) as res:
                self.assertEqual(res.status, 502)

    async def test_missing_git_files_on_old_host_never_falls_back(self):
        calls = []

        async def reply(request):
            calls.append((request.path, request.query["path"]))
            raise web.HTTPNotFound()

        self.reply = reply
        async with self.client.get("/git-files", params={"path": "/repo + 子"}) as res:
            self.assertEqual(res.status, 404)
        self.assertEqual(calls, [("/v1/files/git-files", "/repo + 子")])

    async def test_commit_pairs_never_reach_a_legacy_working_tree_handler(self):
        requests = []

        async def reply(request):
            requests.append(request.path)
            return web.json_response({"snapshot": "working file"})

        self.reply = reply
        params = {"path": "/repo", "base": "a" * 40, "head": "b" * 40}
        for path in ("/git-status", "/git-diff"):
            if path == "/git-diff":
                params["file"] = "app.py"
            async with self.client.get(path, params=params) as res:
                self.assertEqual(res.status, 404)
        self.assertEqual(requests, [])
        del params["head"]
        async with self.client.get("/git-diff", params=params) as res:
            self.assertEqual(res.status, 200)
            self.assertEqual(requests, ["/v1/files/git-diff"])

    async def test_metadata_limit_applies_after_decoding_and_diff_is_literal(self):
        text = "你好, Git".encode()
        body = b'{"diff":"' + b"a" * 120 + b'"}'

        async def reply(request):
            self.assertEqual(request.content_type, "application/octet-stream")
            self.assertEqual(await request.read(), text)
            return web.Response(
                body=gzip.compress(body),
                content_type="application/json",
                headers={"Content-Encoding": "gzip"},
            )

        self.reply = reply
        async with self.client.post("/git-diff", data=text) as res:
            self.assertEqual(await res.read(), body)
        with patch.object(proxy, "_MAX_METADATA", 64):
            async with self.client.post("/git-diff", data=text) as res:
                self.assertEqual(res.status, 502)

    async def slow_response(self, request):
        self.started.set()
        response = web.StreamResponse()
        if request.path.endswith("preview"):
            response.content_type = "application/json"
        response.content_length = 12
        await response.prepare(request)
        await response.write(b"first-")
        await self.resume.wait()
        await response.write(b"second")
        return response

    async def test_revocation_while_reading_preview_discards_body(self):
        self.reply = self.slow_response
        async with asyncio.timeout(4):
            pending = asyncio.create_task(self.client.get("/preview"))
            await self.headers_checked.wait()
            self.allowed = False
            self.resume.set()
            async with await pending as res:
                self.assertEqual(res.status, 401)
                self.assertNotIn(b"second", await res.read())

    async def test_disabling_a_host_discards_a_pending_preview(self):
        self.reply = self.slow_response
        async with asyncio.timeout(4):
            pending = asyncio.create_task(self.client.get("/preview"))
            await self.headers_checked.wait()
            self.remote.return_value = None
            self.resume.set()
            async with await pending as res:
                self.assertEqual(res.status, 410)
                self.assertNotIn(b"second", await res.read())

    async def test_revoked_download_fails_instead_of_saving_a_short_file(self):
        self.reply = self.slow_response
        async with asyncio.timeout(4), self.client.get("/download") as res:
            self.assertEqual(await res.content.readexactly(6), b"first-")
            self.allowed = False
            self.resume.set()
            with self.assertRaises(ClientPayloadError):
                await res.read()

    async def test_broken_upstream_never_finishes_a_chunked_download(self):
        async def reply(request):
            response = web.StreamResponse()
            await response.prepare(request)
            await response.write(b"first")
            await self.resume.wait()
            request.transport.abort()
            return response

        self.reply = reply
        async with asyncio.timeout(4), self.client.get("/download") as res:
            self.assertIsNone(res.content_length)
            self.assertEqual(await res.content.readexactly(5), b"first")
            self.resume.set()
            with self.assertRaises(ClientPayloadError):
                await res.read()

    async def test_upload_relays_a_window_before_first_chunk_ack(self):
        chunks = [bytes([i]) * 262144 for i in range(4)]

        async def delayed_acks(ws):
            await ws.receive_json()
            await ws.send_json({"received": 0})
            for chunk in chunks:
                if await ws.receive_bytes() != chunk:
                    return
            for i in range(1, 5):
                await ws.send_json({"received": i * 262144})
            if await ws.receive_str() == "commit":
                await ws.send_json({"done": True})

        self.receive_upload = delayed_acks
        async with asyncio.timeout(4), self.client.ws_connect("/write") as ws:
            await ws.send_json({"action": "upload", "size": 1048576, "path": "/unused"})
            self.assertEqual(await ws.receive_json(), {"received": 0})
            for chunk in chunks:
                await ws.send_bytes(chunk)
            for i in range(1, 5):
                self.assertEqual(await ws.receive_json(), {"received": i * 262144})
            await ws.send_str("commit")
            self.assertEqual(await ws.receive_json(), {"done": True})

    async def test_revocation_before_upload_commit_leaves_no_file(self):
        dest = self.root / "file"

        async def receive(ws):
            await ws.receive_json()
            await ws.send_json({"received": 0})
            data = await ws.receive_bytes()
            await ws.send_json({"received": len(data)})
            msg = await ws.receive()
            if msg.data == "commit":
                dest.write_bytes(data)

        self.receive_upload = receive
        async with asyncio.timeout(4), self.client.ws_connect("/write") as ws:
            await ws.send_json({"action": "upload", "size": 3, "path": str(dest)})
            self.assertEqual(await ws.receive_json(), {"received": 0})
            await ws.send_bytes(b"abc")
            self.assertEqual(await ws.receive_json(), {"received": 3})
            self.allowed = False
            await ws.send_str("commit")
            self.assertEqual((await ws.receive()).type, web.WSMsgType.CLOSE)
        self.assertFalse(dest.exists())

    async def test_partial_delete_preserves_state_without_replaying_request(self):
        calls = []

        async def reply(request):
            calls.append(await request.json())
            return web.Response(status=409, headers={"X-Delete-State": "partial"})

        self.reply = reply
        body = {"confirm": "/file", "permanent": True}
        async with self.client.post("/delete", json=body) as res:
            self.assertEqual(res.status, 409)
            self.assertEqual(res.headers["X-Delete-State"], "partial")
        self.assertEqual(calls, [body])
