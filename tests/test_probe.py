import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import server
from rexapi import Frames, attach


class Protocol(unittest.TestCase):
    def test_all_splits(self):
        prefix = b"\x1b_rex1;12;"
        snap = b"GHOSTSNP\x01\x00\x1b_rex1;1;xxx"
        resize = prefix + b'{"type":"resize","cols":81,"rows":27}\x1b\\'
        data = snap + resize + b"one" + resize + b"two"
        for i in range(len(data) + 1):
            p = Frames(prefix)
            events = list(p.feed(data[:i])) + list(p.feed(data[i:]))
            self.assertEqual([v for k, v in events if k == "snapshot"], [snap])
            self.assertEqual([v["cols"] for k, v in events if k == "resize"], [81, 81])
            self.assertEqual(b"".join(v for k, v in events if k == "output"), b"onetwo")

    def test_bad_snapshot(self):
        with self.assertRaises(ValueError):
            list(Frames(b"@").feed(b'bad@{"type":"resize"}\x1b\\'))


class Boundaries(unittest.IsolatedAsyncioTestCase):
    async def test_input_batches_keep_boundaries_and_limit(self):
        inbox = asyncio.Queue(1)
        ws = AsyncMock()
        access = {"type": "access", "enabled": False}

        def packet(data):
            return SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps(data))

        def key(data):
            return packet({"type": "input", "data": data})

        ws.receive.side_effect = [
            key("abc"),
            key("汉字"),
            packet(access),
            key("d"),
            key("x" * 16384),
            SimpleNamespace(type=web.WSMsgType.BINARY, data=b"image"),
            SimpleNamespace(type=web.WSMsgType.CLOSE),
        ]
        async with asyncio.timeout(1):
            task = asyncio.create_task(server.collect_inputs(ws, inbox, lambda: True))
            self.assertEqual(await inbox.get(), ["abc", "汉字"])
            self.assertEqual(await inbox.get(), access)
            self.assertEqual(await inbox.get(), ["d"])
            self.assertEqual(await inbox.get(), ["x" * 16384])
            self.assertEqual(await inbox.get(), b"image")
            await task

    async def test_control_frames_preserve_rpc_and_match_only_current_ping(self):
        rex = server.Rex("test")
        rex.ws = AsyncMock()
        pong = asyncio.Event()
        rex.probe = b"current", pong
        response = SimpleNamespace(type=web.WSMsgType.TEXT, data="{}")
        rex.ws.receive.side_effect = [
            SimpleNamespace(type=web.WSMsgType.PING, data=b"remote"),
            SimpleNamespace(type=web.WSMsgType.PONG, data=b"old"),
            response,
            SimpleNamespace(type=web.WSMsgType.PONG, data=b"current"),
            response,
        ]
        self.assertIs(await rex.control_frame(), response)
        rex.ws.pong.assert_awaited_once_with(b"remote")
        self.assertFalse(pong.is_set())
        self.assertIs(await rex.control_frame(), response)
        self.assertTrue(pong.is_set())

    async def test_readonly_probe_is_limited_and_does_not_write(self):
        ref = {"session_id": "s", "block_id": "b"}
        rex, ws = AsyncMock(), AsyncMock()
        rex.reader = asyncio.get_running_loop().create_future()
        ready = asyncio.Event()
        replied = asyncio.Event()

        async def output(*args):
            yield "snapshot", b"fake"
            ready.set()
            await asyncio.Event().wait()

        async def send(packet):
            if packet["type"] == "pong":
                self.assertEqual(packet["seq"], 3)
                replied.set()

        seqs = ["invalid", 3, 4]

        async def receive():
            await ready.wait()
            if seqs:
                return SimpleNamespace(
                    type=web.WSMsgType.TEXT,
                    data=json.dumps({"type": "ping", "seq": seqs.pop(0)}),
                )
            await replied.wait()
            return SimpleNamespace(type=web.WSMsgType.CLOSE)

        ws.send_json.side_effect = send
        ws.receive.side_effect = receive
        with (
            patch.object(server, "attach", AsyncMock(return_value=ref)),
            patch.object(server, "frames", output),
        ):
            await asyncio.wait_for(server.bridge(ws, rex, "C", "s", "b"), 1)
        rex.call.assert_not_called()
        rex.ping.assert_awaited_once()

    async def test_service_login(self):
        headers = {"Host": "localhost:8080", "Origin": "http://localhost:8080"}
        address = "\0rex-web-test-" + server.secrets.token_hex(10)
        self.enterContext(patch.object(server.local_login, "ADDRESS", address))
        self.enterContext(patch.object(server, "origin", headers["Origin"]))
        self.enterContext(patch.object(server, "codes", {}))
        self.enterContext(patch.object(server, "sessions", {}))
        async with TestClient(TestServer(server.make_app([], service=True))) as c:
            self.assertFalse(server.codes)
            for expired in (True, False):
                reader, writer = await asyncio.open_unix_connection(address)
                code = (await reader.readline()).decode().strip()
                writer.close()
                await writer.wait_closed()
                self.assertIn(code, server.codes)
                if expired:
                    server.codes[code] = time.monotonic() - 1
                for expected in (403 if expired else 200, 403):
                    response = await c.post("/api/login", headers=headers, data=code)
                    self.assertEqual(response.status, expected)

    async def test_auth(self):
        async def allowed(request):
            return web.Response(status=204)

        app = web.Application(middlewares=[server.guard])
        app.router.add_post("/api/login", server.login)
        app.router.add_get("/api/C/terminal", allowed)
        async with TestClient(TestServer(app)) as c:
            headers = {"Host": "localhost:8080", "Origin": "http://localhost:8080"}
            with (
                patch.object(server, "origin", headers["Origin"]),
                patch.object(server, "codes", {"code": float("inf")}),
                patch.object(server, "sessions", {}),
            ):
                route = "/api/C/terminal"
                self.assertEqual((await c.get(route, headers=headers)).status, 401)
                res = await c.post("/api/login", headers=headers, data="code")
                self.assertEqual(res.status, 200)
                self.assertEqual(
                    (await c.post("/api/login", headers=headers, data="code")).status,
                    403,
                )
                key = res.cookies[server.cookie].value
                headers["Cookie"] = server.cookie + "=" + key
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
                server.sessions[key] = time.monotonic() - 1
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
        app.router.add_get("/api/auth", server.auth)
        app.router.add_post("/api/logout", server.logout)
        app.router.add_get("/api/local/terminal", hold)
        app.router.add_get("/api/local/files/write", hold)
        expires = time.monotonic() + 60
        async with TestClient(TestServer(app)) as c:
            url = str(c.make_url("/")).rstrip("/")
            with (
                patch.object(server, "origin", url),
                patch.object(server, "sessions", {"one": expires, "two": expires}),
            ):
                headers = {"Origin": url, "Cookie": server.cookie + "=one"}
                other = {**headers, "Cookie": server.cookie + "=two"}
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
                self.assertEqual(res.cookies[server.cookie]["max-age"], "0")
                self.assertEqual(
                    (await c.get("/api/auth", headers=headers)).status, 401
                )
                self.assertEqual((await c.get("/api/auth", headers=other)).status, 204)
                async with asyncio.timeout(3):
                    for ws in sockets:
                        await ws.receive()
                        self.assertTrue(ws.closed)
                self.assertIn("two", server.streams)
                await second.close()

    async def test_stream_failure_is_sanitized(self):
        rex = AsyncMock()
        rex.reader = asyncio.get_running_loop().create_future()

        async def broken(*args):
            raise AssertionError("private output")
            yield

        ws = AsyncMock()
        ws.receive.side_effect = asyncio.Event().wait
        with (
            patch.object(
                server,
                "attach",
                AsyncMock(return_value={"session_id": "s", "block_id": "b"}),
            ),
            patch.object(server, "frames", broken),
            self.assertLogs("server") as logs,
        ):
            await asyncio.wait_for(server.bridge(ws, rex, "testhost", "s", "b"), 1)
        self.assertIn("testhost output internal AssertionError", logs.output[0])
        self.assertNotIn("private", logs.output[0])
        self.assertFalse(rex.reader.cancelled())

    async def test_exited_session(self):
        rex = AsyncMock()
        rex.call.return_value = {"view": {"session_id": "s"}}
        ws = AsyncMock()
        await server.bridge(ws, rex, "C", "s", "b")
        ws.send_json.assert_awaited_once_with({"type": "exit"})
        rex.call.side_effect = [RuntimeError("missing"), {}]
        ws.reset_mock()
        await server.bridge(ws, rex, "B", "s", "b")
        ws.send_json.assert_awaited_once_with({"type": "exit"})

    async def test_wrong_block(self):
        rex = AsyncMock()
        rex.call.return_value = {"view": {"windows": []}}
        with self.assertRaises(ValueError):
            await attach(rex, "s", "foreign")

    async def test_readonly(self):
        for msg in [
            {"type": "input", "data": "x"},
            {"type": "resize", "cols": 80, "rows": 24},
        ]:
            ready = asyncio.Event()

            async def stream(*args, ready=ready):
                yield "snapshot", b"fake"
                ready.set()
                await asyncio.Event().wait()

            async def receive(ready=ready, msg=msg):
                await ready.wait()
                return SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps(msg))

            ws = AsyncMock()
            ws.receive.side_effect = receive
            rex = AsyncMock()
            rex.reader = asyncio.get_running_loop().create_future()
            with (
                patch.object(
                    server,
                    "attach",
                    AsyncMock(return_value={"session_id": "s", "block_id": "b"}),
                ),
                patch.object(server, "frames", stream),
                patch.object(server, "temporary", {("C", "s", "b")}),
            ):
                await asyncio.wait_for(server.bridge(ws, rex, "B", "s", "b"), 1)
                rex.call.assert_not_called()

    async def test_input_grant_is_connection_and_route_scoped(self):
        ref = {"session_id": "s", "block_id": "b"}
        rex = AsyncMock()
        rex.reader = asyncio.get_running_loop().create_future()

        async def connect(messages):
            event = asyncio.Event()

            async def stream(*args):
                yield "snapshot", b"fake"
                event.set()
                await asyncio.Event().wait()

            async def receive():
                await event.wait()
                if not messages:
                    return SimpleNamespace(type=web.WSMsgType.CLOSE)
                return SimpleNamespace(
                    type=web.WSMsgType.TEXT, data=json.dumps(messages.pop(0))
                )

            ws = AsyncMock()
            ws.receive.side_effect = receive
            with (
                patch.object(server, "attach", AsyncMock(return_value=ref)),
                patch.object(server, "frames", stream),
            ):
                await asyncio.wait_for(server.bridge(ws, rex, "C", "s", "b"), 1)

        write = {"type": "input", "data": "x"}
        access = {"type": "access", "target": {"host": "C", **ref}, "enabled": True}
        await connect([{**access, "target": {**ref, "host": "B"}}, write])
        rex.call.assert_not_called()
        await connect([access, write, {**access, "enabled": False}, write])
        await connect([write])
        rex.call.assert_awaited_once_with(
            server.TERM + ".write", **ref, args={"data": "x"}
        )


class ControlRouting(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from rexapi import Rex

        self.r = Rex("fake")
        self.sent = asyncio.Queue()
        self.incoming = asyncio.Queue()
        self.r.ws = AsyncMock()
        self.r.ws.receive.side_effect = self.incoming.get
        self.r.ws.send_json.side_effect = self.sent.put
        self.r.reader = asyncio.create_task(self.r.read())

    async def asyncTearDown(self):
        self.r.reader.cancel()
        await asyncio.gather(self.r.reader, return_exceptions=True)
        self.assertFalse(self.r.pending)

    async def sent_id(self):
        return (await asyncio.wait_for(self.sent.get(), 1))["id"]

    def reply(self, rid):
        msg = {"type": "response", "id": rid, "payload": {"received": rid}}
        self.incoming.put_nowait(
            SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps(msg))
        )

    async def test_reverse_replies_and_cancelled_late_reply(self):
        tasks = [asyncio.create_task(self.r.call("session.view")) for _ in range(9)]
        ids = [await self.sent_id() for _ in range(8)]
        self.assertTrue(self.sent.empty())
        tasks[0].cancel()
        with self.assertRaises(asyncio.CancelledError):
            await tasks[0]
        ids.append(await self.sent_id())
        self.reply(ids[0])
        for rid in reversed(ids[1:]):
            self.reply(rid)
        results = await asyncio.wait_for(asyncio.gather(*tasks[1:]), 1)
        self.assertEqual([x["received"] for x in results], ids[1:])

    async def test_serial_writes_and_disconnect(self):
        writes = [asyncio.create_task(self.r.call("session.create")) for _ in range(2)]
        first = await self.sent_id()
        self.assertTrue(self.sent.empty())
        self.reply(first)
        await self.sent_id()
        read = asyncio.create_task(self.r.call("session.view"))
        await self.sent_id()
        self.incoming.put_nowait(SimpleNamespace(type=web.WSMsgType.CLOSE))
        await writes[0]
        for task in (writes[1], read):
            with self.assertRaises(ConnectionError):
                await task
