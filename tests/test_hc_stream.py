"""Verify the Web protocol against real, disposable herdr-core PTYs."""

import asyncio
import io
import sys
import threading
import unittest
import uuid
from unittest.mock import patch

from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

import attachments
from ade.hc import HcClient
from ade.stream import Hub
from tests.hc_fixture import isolated_hc


class HcWebStream(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = await self.enterAsyncContext(isolated_hc())
        self.hc = await self.enterAsyncContext(HcClient(self.path))
        self.host_instance = str(uuid.uuid4())

    async def start(self, argv=None, *, on_idle=None):
        tid = str(uuid.uuid4())
        record = await self.hc.call(
            "terminal.run",
            argv=argv or ["/bin/cat"],
            labels={"ade.id": tid},
            cwd=str(self.path.parent),
            no_parent=True,
            size=[84, 26],
        )
        hub = Hub(
            self.path,
            record["address"],
            tid,
            host_instance=self.host_instance,
            image_root=self.path.parent / "images",
            on_idle=on_idle,
        )
        app = web.Application()
        app.router.add_get("/stream", hub.serve)
        self.addAsyncCleanup(hub.shutdown)
        client = await self.enterAsyncContext(TestClient(TestServer(app)))
        return hub, client

    async def open(self, client, owner="free", *, size=None, local=None):
        params = {"local_input": local.terminal_id} if local else {}
        ws = await client.ws_connect("/stream", params=params)
        async with asyncio.timeout(4):
            grid = await ws.receive_json()
            self.assertEqual(grid["type"], "resize")
            if size:
                self.assertEqual((grid["cols"], grid["rows"]), size)
            self.assertTrue((await ws.receive_bytes()).startswith(b"V\x18\x1b["))
            self.assertEqual(
                await ws.receive_json(),
                {
                    "type": "ready",
                    "host_instance": self.host_instance,
                    "owner": owner,
                    "writable": local is not None,
                    **({"local_input": True} if local else {}),
                    "resizable": False,
                },
            )
        return ws

    async def until(self, ws, event):
        async with asyncio.timeout(4):
            output = bytearray()
            async for frame in ws:
                if frame.type == WSMsgType.BINARY:
                    self.assertEqual(frame.data[:1], b"D")
                    output.extend(frame.data[1:])
                    if isinstance(event, bytes) and event in output:
                        return
                elif frame.type == WSMsgType.TEXT:
                    msg = frame.json()
                    if msg["type"] == event:
                        return msg
        self.fail(f"Socket closed before {event!r}")

    async def access(self, ws, hub, enabled=True):
        await ws.send_json(
            {
                "type": "access",
                "target": hub.terminal_id,
                "enabled": enabled,
                "epoch": 0,
            }
        )
        self.assertIs((await self.until(ws, "access"))["writable"], enabled)

    async def leave(self, ws, hub):
        await ws.close()
        async with asyncio.timeout(4):
            while not hub.empty:
                await asyncio.sleep(0.01)

    async def test_resume_checks_host_and_writer_without_claiming_grid(self):
        hub, client = await self.start()
        # A page-local input switch may be locked. Its persistent transport
        # capability must not count as a legacy grant on this host.
        local = await self.open(client, local=hub)
        first = await self.open(client)
        second = await self.open(client)

        async def resume(ws, instance, reason=None):
            await ws.send_json(
                {
                    "type": "access",
                    "target": hub.terminal_id,
                    "enabled": True,
                    "epoch": 0,
                    "resume": instance,
                }
            )
            reply = await self.until(ws, "access")
            self.assertEqual(reply.get("reason"), reason)
            self.assertIs(reply["writable"], reason is None)

        await resume(first, None, "host_changed")
        await resume(first, str(uuid.uuid4()), "host_changed")
        await resume(first, self.host_instance)
        await resume(second, self.host_instance, "other_writer")
        self.assertIsNone(hub.owner)
        await self.access(second, hub)
        await self.access(first, hub, False)
        await resume(first, self.host_instance, "other_writer")
        await self.access(second, hub, False)
        await resume(first, self.host_instance)
        await local.close()
        await second.close()
        await self.leave(first, hub)

    async def test_parking_retires_renderer_without_another_grant(self):
        hub, client = await self.start()
        first = await self.open(client, local=hub)
        other = await self.open(client, local=hub)
        self.assertIsNone(hub._writer)
        await first.send_json({"type": "fit", "cols": 95, "rows": 28})
        self.assertEqual((await self.until(other, "owner"))["value"], "other")
        await first.send_json({"type": "visibility", "visible": False})
        self.assertEqual((await self.until(other, "owner"))["value"], "free")
        await first.send_json({"type": "take", "cols": 42, "rows": 10})
        await first.send_json({"type": "input", "data": "hidden-key\r"})
        await first.send_json({"type": "automatic", "data": "hidden-answer\r"})
        await first.send_json({"type": "ping", "seq": 1})
        await self.until(first, "pong")
        self.assertIsNone(hub.owner)
        # The hidden viewer still observes output. The visible peer is now
        # the sole automatic responder, without having to claim the grid.
        await other.send_json({"type": "automatic", "data": "shown-answer\r"})
        await self.until(first, b"shown-answer")
        await first.send_json({"type": "visibility", "visible": True})
        await first.send_json({"type": "input", "data": "first-key\r"})
        await self.until(other, b"first-key")
        await other.send_json({"type": "input", "data": "other-key\r"})
        await self.until(first, b"other-key")
        self.assertIsNone(hub.owner)
        text = (await self.hc.call("terminal.read", terminal=hub.address))["text"]
        self.assertNotIn("hidden-", text)
        row = await self.hc.call("terminal.get", terminal=hub.address)
        self.assertEqual((row["cols"], row["rows"]), (95, 28))

    async def test_visibility_cannot_grant_another_target(self):
        _, client = await self.start()
        async with client.ws_connect(
            "/stream", params={"local_input": str(uuid.uuid4())}
        ) as ws:
            self.assertEqual((await ws.receive_json(timeout=4))["type"], "resize")
            self.assertEqual((await ws.receive_bytes(timeout=4))[:1], b"V")
            ready = await self.until(ws, "ready")
            self.assertFalse(ready["writable"])
            self.assertNotIn("local_input", ready)
            await ws.send_json({"type": "visibility", "visible": True})
            self.assertEqual((await ws.receive(timeout=4)).data, 1008)

    async def fitted(self, hub, client):
        ws = await self.open(client)
        await self.access(ws, hub)
        await ws.send_json({"type": "fit", "cols": 92, "rows": 31})
        await self.until(ws, "resize")
        return ws

    async def test_reconnect_keeps_the_grid_but_not_ownership(self):
        hub, client = await self.start()
        ws = await self.fitted(hub, client)
        writer = hub._writer
        await self.leave(ws, hub)
        self.assertIsNone(hub.owner)
        again = await self.open(client, size=(92, 31))
        self.assertIs(
            hub._writer, None if "size_control" in self.hc.features else writer
        )
        self.assertIsNone(hub._expiry)
        await self.leave(again, hub)

        # An independent native viewer may resize during the grace period.
        # Rejoining as an observer must not reapply the old Web grid.
        native = await self.hc.attach(hub.address, 109, 42)
        await anext(native)
        back = await self.open(client, size=(109, 42))
        await self.access(back, hub)
        await back.send_json({"type": "input", "data": "checking\r"})
        await self.until(back, b"checking")
        row = await self.hc.call("terminal.get", terminal=hub.address)
        self.assertEqual((row["cols"], row["rows"]), (109, 42))
        await native.close()

    async def test_idle_writer_cleanup(self):
        for mode in ("observer", "timeout", "transport", "shutdown"):
            with (
                self.subTest(mode=mode),
                patch("ade.stream.RECONNECT_GRACE", 0 if mode == "timeout" else 30),
            ):
                removed = asyncio.Event()
                hub, client = await self.start(
                    on_idle=lambda _, event=removed: event.set()
                )
                if mode == "observer":
                    await self.leave(await self.open(client), hub)
                else:
                    ws = await self.fitted(hub, client)
                    await self.leave(ws, hub)
                    if mode == "transport" and "size_control" not in self.hc.features:
                        hub._hc._writer.transport.abort()
                    elif mode == "shutdown":
                        await hub.shutdown()
                async with asyncio.timeout(2):
                    await removed.wait()
                self.assertIsNone(hub._hc)
                self.assertIsNone(hub._drain)
                self.assertIsNone(hub._expiry)

    async def test_new_viewer_during_expired_writer_teardown(self):
        removed, closing, resume = asyncio.Event(), asyncio.Event(), asyncio.Event()
        hub, client = await self.start(on_idle=lambda _: removed.set())
        ws = await self.fitted(hub, client)
        close = hub._stack.aclose

        async def delay():
            closing.set()
            await resume.wait()
            await close()

        with (
            patch.object(hub._stack, "aclose", delay),
            patch("ade.stream.RECONNECT_GRACE", 0),
        ):
            async with asyncio.timeout(4):
                try:
                    # Immediate detach may wait for aclose before completing
                    # the WebSocket close handshake.
                    leaving = asyncio.create_task(ws.close())
                    await closing.wait()
                    incoming = asyncio.create_task(self.open(client))
                    while hub.empty:
                        await asyncio.sleep(0.01)
                finally:
                    resume.set()
                await leaving
                replacement = await incoming
        self.assertFalse(removed.is_set())
        await self.leave(replacement, hub)
        async with asyncio.timeout(2):
            await removed.wait()

    async def test_shared_input_independent_grid_and_release(self):
        hub, client = await self.start()
        desktop = await self.open(client)
        await self.access(desktop, hub)
        await desktop.send_json({"type": "fit", "cols": 104, "rows": 34})
        self.assertEqual((await self.until(desktop, "owner"))["value"], "self")
        phone = await self.open(client, owner="other")
        await self.access(phone, hub)
        await phone.send_json({"type": "fit", "cols": 50, "rows": 20})
        await self.until(phone, "occupied")
        await phone.send_json({"type": "input", "data": "手机回复\r"})
        await self.until(desktop, "手机回复".encode())
        row = await self.hc.call("terminal.get", terminal=hub.address)
        self.assertEqual((row["cols"], row["rows"]), (104, 34))

        await phone.send_json({"type": "take", "cols": 50, "rows": 20})
        self.assertEqual((await self.until(desktop, "owner"))["value"], "other")
        self.assertEqual((await self.until(phone, "owner"))["value"], "self")
        await phone.send_json({"type": "release"})
        self.assertEqual((await self.until(desktop, "owner"))["value"], "free")
        await desktop.send_json({"type": "fit", "cols": 100, "rows": 32})
        await self.until(desktop, "owner")
        await self.access(desktop, hub, False)
        self.assertIsNone(hub.owner)

    async def test_history_is_painted_before_enabling_input(self):
        program = (
            "print(('x' * 76 + '\\n') * 700); print('PAINTED', flush=True); input()"
        )
        hub, client = await self.start([sys.executable, "-I", "-c", program])
        async with asyncio.timeout(5):
            while True:
                snap = await self.hc.call("terminal.read", terminal=hub.address)
                if "PAINTED" in snap["text"]:
                    break
                await asyncio.sleep(0.02)
            ws = await client.ws_connect("/stream")
            self.assertEqual((await ws.receive_json())["type"], "resize")
            first = await ws.receive_bytes()
            self.assertEqual(first[:1], b"V")
            paint = bytearray(first[1:])
            async for frame in ws:
                if frame.type == WSMsgType.TEXT:
                    self.assertEqual(frame.json()["type"], "ready")
                    break
                self.assertEqual(frame.data[:1], b"D")
                paint.extend(frame.data[1:])
            self.assertGreater(len(paint), 32768)
            self.assertIn(b"PAINTED", paint)
            self.assertIn(b"\x1b[?9001l", paint)

    async def test_read_only_reconnect_and_terminal_isolation(self):
        hub, client = await self.start()
        other, _ = await self.start()
        first = await self.open(client)
        await self.access(first, hub)
        await first.send_json({"type": "input", "data": "first-only\r"})
        await self.until(first, b"first-only")
        await self.leave(first, hub)
        for message in (
            {"type": "input", "data": "unexpected\r"},
            {
                "type": "access",
                "enabled": True,
                "epoch": 0,
                "target": other.terminal_id,
            },
            {"type": "access", "enabled": True, "epoch": 1, "target": hub.terminal_id},
        ):
            ws = await self.open(client)
            await ws.send_json(message)
            self.assertEqual((await ws.receive(timeout=4)).data, 1008)
        text = (await self.hc.call("terminal.read", terminal=hub.address))["text"]
        self.assertIn("first-only", text)
        self.assertNotIn("unexpected", text)
        self.assertNotIn(
            "first-only",
            (await self.hc.call("terminal.read", terminal=other.address))["text"],
        )

    async def test_native_grid_survives_mobile_reply_and_transport_loss(self):
        hub, client = await self.start()
        native = await self.hc.attach(hub.address, 99, 37)
        await anext(native)
        ws = await self.open(client)
        await self.access(ws, hub)
        await ws.send_json({"type": "automatic", "data": "query\r"})
        await self.until(ws, b"query")
        await native.resize(108, 49)
        self.assertEqual((await self.until(ws, "resize"))["cols"], 108)
        await ws.send_json({"type": "input", "data": "mobile\r"})
        await self.until(ws, b"mobile")
        row = await self.hc.call("terminal.get", terminal=hub.address)
        self.assertEqual((row["cols"], row["rows"]), (108, 49))

        # Drop only this hub's transport. No replay and no inherited write
        # grant on a new connection to the same, still-running terminal.
        hub._hc._writer.transport.abort()
        async with asyncio.timeout(4):
            while not ws.closed:
                await ws.receive()
        self.assertEqual(ws.close_code, 1011)
        reopened = await self.open(client)
        await reopened.close()
        await native.close()

    async def test_automatic_only_from_authorized_grid_owner(self):
        hub, client = await self.start()
        owner, peer = await self.open(client), await self.open(client)
        await self.access(owner, hub)
        await owner.send_json({"type": "fit", "cols": 92, "rows": 28})
        await self.until(owner, "owner")
        await self.access(peer, hub)
        await peer.send_json({"type": "automatic", "data": "duplicate\r"})
        await peer.send_json({"type": "ping", "seq": 1})
        self.assertEqual((await self.until(peer, "pong"))["seq"], 1)
        await owner.send_json({"type": "automatic", "data": "primary\r"})
        await self.until(peer, b"primary")
        text = (await self.hc.call("terminal.read", terminal=hub.address))["text"]
        self.assertNotIn("duplicate", text)
        await owner.send_bytes(b"invalid")
        await self.until(owner, "imageError")
        await owner.close()
        self.assertEqual((await self.until(peer, "owner"))["value"], "free")
        await hub.shutdown()
        self.assertEqual(
            (await self.hc.call("terminal.get", terminal=hub.address))["state"], "live"
        )

    async def test_wrong_identity_never_paints_and_command_exit_has_code(self):
        hub, client = await self.start(["/bin/sh", "-c", "read x; exit 17"])
        tid = hub.terminal_id
        hub.terminal_id = str(uuid.uuid4())
        denied = await client.ws_connect("/stream")
        # An identity mismatch is not evidence that the process exited.
        self.assertEqual((await denied.receive(timeout=4)).type, WSMsgType.CLOSE)
        self.assertEqual(denied.close_code, 1011)
        await denied.close()

        hub.terminal_id = tid
        ws = await self.open(client)
        await self.access(ws, hub)
        await ws.send_json({"type": "input", "data": "finish\r"})
        self.assertEqual((await self.until(ws, "exit"))["code"], 17)

    async def image_tui(self, *, local=False):
        if not sys.platform.startswith("linux"):
            self.skipTest("the ADE host verifies image recipients with Linux procfs")
        # Give a disposable PTY program the comm of a supported TUI. It can
        # change app or modes without changing pid, and records exact input.
        program = r"""
import ctypes, os, tty
tty.setraw(0)
prctl = ctypes.CDLL(None).prctl
prctl(15, b"codex", 0, 0, 0)
os.write(1, b"\x1b[?2004hREADY")
while data := os.read(0, 65536):
    if data == b"mode":
        os.write(1, b"\x1b[?2004lDISABLED")
    elif data == b"app":
        prctl(15, b"sh", 0, 0, 0)
        os.write(1, b"CHANGED")
    else:
        with open("keys", "ab") as f:
            f.write(data)
        os.write(1, b"RECEIVED")
"""
        hub, client = await self.start([sys.executable, "-I", "-c", program])
        async with asyncio.timeout(4):
            while True:
                row = await self.hc.call("terminal.get", terminal=hub.address)
                if (row.get("foreground") or {}).get("name") == "codex":
                    break
                await asyncio.sleep(0.05)
        ws = await self.open(client, local=hub if local else None)
        if not local:
            await self.access(ws, hub)
        buf = io.BytesIO()
        Image.new("RGB", (3, 2)).save(buf, "PNG")
        return hub, ws, buf.getvalue()

    async def test_parking_cancels_staged_image(self):
        hub, ws, data = await self.image_tui(local=True)
        await ws.send_bytes(data)
        await self.until(ws, "staged")
        await ws.send_json({"type": "visibility", "visible": False})
        await ws.send_json({"type": "visibility", "visible": True})
        await ws.send_json({"type": "paste"})
        await self.until(ws, "imageError")
        self.assertFalse((self.path.parent / "keys").exists())
        self.assertFalse(list(hub.image_root.glob("clip-*.png")))

    async def test_image_staging_and_bracketed_path_without_enter(self):
        hub, ws, data = await self.image_tui()
        keys = self.path.parent / "keys"
        await ws.send_bytes(b"bad PNG")
        self.assertEqual((await self.until(ws, "imageError"))["reason"], "upload")
        await ws.send_bytes(data)
        self.assertEqual((await self.until(ws, "staged"))["app"], "codex")
        self.assertFalse(keys.exists())
        (image,) = hub.image_root.glob("clip-*.png")
        self.assertEqual(image.read_bytes(), data)
        self.assertEqual(image.stat().st_mode & 0o777, 0o600)
        await ws.send_json({"type": "paste"})
        self.assertEqual((await self.until(ws, "pasted"))["app"], "codex")
        expected = b"\x1b[200~" + bytes(image) + b"\x1b[201~"
        async with asyncio.timeout(4):
            while not keys.exists() or keys.stat().st_size < len(expected):
                await asyncio.sleep(0.01)
        self.assertEqual(keys.read_bytes(), expected)

    async def test_image_dropped_if_mode_or_process_changes(self):
        for command, marker in (("mode", b"DISABLED"), ("app", b"CHANGED")):
            hub, ws, data = await self.image_tui()
            await ws.send_bytes(data)
            await self.until(ws, "staged")
            await ws.send_json({"type": "input", "data": command})
            await self.until(ws, marker)
            await ws.send_json({"type": "paste"})
            await self.until(ws, "imageError")
            self.assertFalse((self.path.parent / "keys").exists())
            self.assertFalse(list(hub.image_root.glob("clip-*.png")))
            await ws.close()

    async def test_image_cancel_and_revocation_during_upload(self):
        hub, ws, data = await self.image_tui()
        await ws.send_bytes(data)
        await self.until(ws, "staged")
        await ws.send_json({"type": "cancelPaste"})
        await ws.send_json({"type": "paste"})
        await self.until(ws, "imageError")
        self.assertFalse(list(hub.image_root.glob("clip-*.png")))

        started, resume = threading.Event(), threading.Event()
        store = attachments.store_local

        def delayed(*args):
            started.set()
            if not resume.wait(4):
                raise OSError("aborted test upload")
            return store(*args)

        with patch.object(attachments, "store_local", delayed):
            await ws.send_bytes(data)
            self.assertTrue(await asyncio.to_thread(started.wait, 4))
            try:
                await self.access(ws, hub, False)
                await self.access(ws, hub)
            finally:
                resume.set()
            await self.leave(ws, hub)
        self.assertFalse(list(hub.image_root.glob("clip-*.png")))
        self.assertFalse((self.path.parent / "keys").exists())
