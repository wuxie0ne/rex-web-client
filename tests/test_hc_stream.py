"""Verify the Web protocol against real, disposable herdr-core PTYs."""

import asyncio
import io
import sys
import unittest
import uuid
from dataclasses import dataclass

from aiohttp import WSMsgType, WSServerHandshakeError
from PIL import Image

from ade.endpoint import Endpoint
from tests.ade_fixture import host_at
from tests.hc_client import HcClient
from tests.hc_fixture import isolated_hc


@dataclass(frozen=True)
class Terminal:
    address: str
    terminal_id: str


class HcWebStream(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = await self.enterAsyncContext(isolated_hc())
        self.hc = await self.enterAsyncContext(HcClient(self.path))
        root = self.path.parent / "server"
        self.images = root / "attachments"
        sock = await self.enterAsyncContext(host_at(root, self.path, profiles={}))
        self.endpoint = Endpoint.from_config({"socket": str(sock)})
        self.client = await self.enterAsyncContext(self.endpoint.connection())
        self.host_instance = (await self.endpoint.request("info"))["instance_id"]

    async def start(self, argv=None):
        created = await self.endpoint.request(
            "terminals",
            {
                "action": "create",
                "key": uuid.uuid4().hex,
                "cwd": str(self.path.parent),
                "argv": argv or ["/bin/cat"],
            },
        )
        tid = created["id"]
        rows = (await self.hc.call("terminal.list", all=True))["terminals"]
        row = next(r for r in rows if r["labels"].get("ade.id") == tid)
        url = f"/v1/terminals/{tid}/stream?local_input={tid}"
        return Terminal(row["address"], tid), url

    async def open(self, url, owner="free", *, size=None):
        ws = await self.client.ws_connect(url)
        self.addAsyncCleanup(ws.close)
        async with asyncio.timeout(4):
            grid = await ws.receive_json()
            self.assertEqual(grid["type"], "resize")
            if size:
                self.assertEqual((grid["cols"], grid["rows"]), size)
            self.assertTrue((await ws.receive_bytes()).startswith(b"V\x18\x1b["))
            ready = await ws.receive_json()
            if owner is None:
                self.assertIn(ready["owner"], ("other", "free"))
                owner = ready["owner"]
            self.assertEqual(
                ready,
                {
                    "type": "ready",
                    "host_instance": self.host_instance,
                    "owner": owner,
                    "writable": True,
                    "local_input": True,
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

    async def test_parking_retires_renderer_without_another_grant(self):
        terminal, url = await self.start()
        first = await self.open(url)
        other = await self.open(url)
        await first.send_json({"type": "fit", "cols": 95, "rows": 28})
        self.assertEqual((await self.until(other, "owner"))["value"], "other")
        await first.send_json({"type": "visibility", "visible": False})
        self.assertEqual((await self.until(other, "owner"))["value"], "free")
        await first.send_json({"type": "take", "cols": 42, "rows": 10})
        await first.send_json({"type": "input", "data": "hidden-key\r"})
        await first.send_json({"type": "automatic", "data": "hidden-answer\r"})
        await first.send_json({"type": "ping", "seq": 1})
        await self.until(first, "pong")
        # The hidden viewer still observes output. The visible peer is now
        # the sole automatic responder, without having to claim the grid.
        await other.send_json({"type": "automatic", "data": "shown-answer\r"})
        await self.until(first, b"shown-answer")
        await first.send_json({"type": "visibility", "visible": True})
        await first.send_json({"type": "input", "data": "first-key\r"})
        await self.until(other, b"first-key")
        await other.send_json({"type": "input", "data": "other-key\r"})
        await self.until(first, b"other-key")
        text = (await self.hc.call("terminal.read", terminal=terminal.address))["text"]
        self.assertNotIn("hidden-", text)
        row = await self.hc.call("terminal.get", terminal=terminal.address)
        self.assertEqual((row["cols"], row["rows"]), (95, 28))

    async def test_stream_requires_exact_local_input_target(self):
        _, url = await self.start()
        for params in ({}, {"local_input": str(uuid.uuid4())}, {"write": "true"}):
            with self.assertRaises(WSServerHandshakeError) as denied:
                await self.client.ws_connect(url.partition("?")[0], params=params)
            self.assertEqual(denied.exception.status, 400)

    async def fitted(self, url):
        ws = await self.open(url)
        await ws.send_json({"type": "fit", "cols": 92, "rows": 31})
        await self.until(ws, "resize")
        return ws

    async def test_reconnect_keeps_the_grid_but_not_ownership(self):
        terminal, url = await self.start()
        ws = await self.fitted(url)
        await ws.close()
        again = await self.open(url, size=(92, 31))
        await again.close()

        # An independent native viewer may resize during the grace period.
        # Rejoining as an observer must not reapply the old Web grid.
        native = await self.hc.attach(terminal.address, 109, 42)
        await anext(native)
        back = await self.open(url, size=(109, 42))
        await back.send_json({"type": "input", "data": "checking\r"})
        await self.until(back, b"checking")
        row = await self.hc.call("terminal.get", terminal=terminal.address)
        self.assertEqual((row["cols"], row["rows"]), (109, 42))
        await native.close()

    async def test_new_viewer_during_writer_teardown(self):
        _, url = await self.start()
        ws = await self.fitted(url)
        for i in range(4):
            _, ws = await asyncio.gather(ws.close(), self.open(url, owner=None))
            marker = f"rejoined-{i}"
            await ws.send_json({"type": "input", "data": marker + "\r"})
            await self.until(ws, marker.encode())

    async def test_shared_input_independent_grid_and_release(self):
        terminal, url = await self.start()
        desktop = await self.open(url)
        await desktop.send_json({"type": "fit", "cols": 104, "rows": 34})
        self.assertEqual((await self.until(desktop, "owner"))["value"], "self")
        phone = await self.open(url, owner="other")
        await phone.send_json({"type": "fit", "cols": 50, "rows": 20})
        await self.until(phone, "occupied")
        await phone.send_json({"type": "input", "data": "手机回复\r"})
        await self.until(desktop, "手机回复".encode())
        row = await self.hc.call("terminal.get", terminal=terminal.address)
        self.assertEqual((row["cols"], row["rows"]), (104, 34))

        await phone.send_json({"type": "take", "cols": 50, "rows": 20})
        self.assertEqual((await self.until(desktop, "owner"))["value"], "other")
        self.assertEqual((await self.until(phone, "owner"))["value"], "self")
        await phone.send_json({"type": "release"})
        self.assertEqual((await self.until(desktop, "owner"))["value"], "free")
        await desktop.send_json({"type": "fit", "cols": 100, "rows": 32})
        await self.until(desktop, "owner")
        await desktop.send_json({"type": "release"})
        self.assertEqual((await self.until(desktop, "owner"))["value"], "free")

    async def test_history_is_painted_before_enabling_input(self):
        program = (
            "print(('x' * 76 + '\\n') * 700); print('PAINTED', flush=True); input()"
        )
        terminal, url = await self.start([sys.executable, "-I", "-c", program])
        async with asyncio.timeout(5):
            while True:
                snap = await self.hc.call("terminal.read", terminal=terminal.address)
                if "PAINTED" in snap["text"]:
                    break
                await asyncio.sleep(0.02)
            ws = await self.client.ws_connect(url)
            self.addAsyncCleanup(ws.close)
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

    async def test_legacy_access_rejected_and_terminal_isolation(self):
        terminal, url = await self.start()
        other, _ = await self.start()
        first = await self.open(url)
        await first.send_json({"type": "input", "data": "first-only\r"})
        await self.until(first, b"first-only")
        await first.close()
        for message in (
            {
                "type": "access",
                "enabled": True,
                "epoch": 0,
                "target": other.terminal_id,
            },
            {
                "type": "access",
                "enabled": True,
                "epoch": 1,
                "target": terminal.terminal_id,
            },
        ):
            ws = await self.open(url)
            await ws.send_json(message)
            self.assertEqual((await ws.receive(timeout=4)).data, 1008)
        text = (await self.hc.call("terminal.read", terminal=terminal.address))["text"]
        self.assertIn("first-only", text)
        self.assertNotIn(
            "first-only",
            (await self.hc.call("terminal.read", terminal=other.address))["text"],
        )

    async def test_native_grid_survives_mobile_reply_and_reconnect(self):
        terminal, url = await self.start()
        native = await self.hc.attach(terminal.address, 99, 37)
        await anext(native)
        ws = await self.open(url)
        await ws.send_json({"type": "automatic", "data": "query\r"})
        await self.until(ws, b"query")
        await native.resize(108, 49)
        self.assertEqual((await self.until(ws, "resize"))["cols"], 108)
        await ws.send_json({"type": "input", "data": "mobile\r"})
        await self.until(ws, b"mobile")
        row = await self.hc.call("terminal.get", terminal=terminal.address)
        self.assertEqual((row["cols"], row["rows"]), (108, 49))

        await ws.close()
        reopened = await self.open(url, size=(108, 49))
        await reopened.close()
        await native.close()

    async def test_automatic_only_from_authorized_grid_owner(self):
        terminal, url = await self.start()
        owner, peer = await self.open(url), await self.open(url)
        await owner.send_json({"type": "fit", "cols": 92, "rows": 28})
        await self.until(owner, "owner")
        await peer.send_json({"type": "automatic", "data": "duplicate\r"})
        await peer.send_json({"type": "ping", "seq": 1})
        self.assertEqual((await self.until(peer, "pong"))["seq"], 1)
        await owner.send_json({"type": "automatic", "data": "primary\r"})
        await self.until(peer, b"primary")
        text = (await self.hc.call("terminal.read", terminal=terminal.address))["text"]
        self.assertNotIn("duplicate", text)
        await owner.send_bytes(b"invalid")
        await self.until(owner, "imageError")
        await owner.close()
        self.assertEqual((await self.until(peer, "owner"))["value"], "free")
        await peer.close()
        self.assertEqual(
            (await self.hc.call("terminal.get", terminal=terminal.address))["state"],
            "live",
        )

    async def test_wrong_identity_never_paints_and_command_exit_has_code(self):
        terminal, url = await self.start(["/bin/sh", "-c", "read x; exit 17"])
        missing = str(uuid.uuid4())
        with self.assertRaises(WSServerHandshakeError) as denied:
            await self.client.ws_connect(url.replace(terminal.terminal_id, missing))
        self.assertEqual(denied.exception.status, 404)
        ws = await self.open(url)
        await ws.send_json({"type": "input", "data": "finish\r"})
        self.assertEqual((await self.until(ws, "exit"))["code"], 17)

    async def image_tui(self):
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
        terminal, url = await self.start([sys.executable, "-I", "-c", program])
        async with asyncio.timeout(4):
            while True:
                row = await self.hc.call("terminal.get", terminal=terminal.address)
                if (row.get("foreground") or {}).get("name") == "codex":
                    break
                await asyncio.sleep(0.05)
        ws = await self.open(url)
        buf = io.BytesIO()
        Image.new("RGB", (3, 2)).save(buf, "PNG")
        return ws, buf.getvalue()

    async def test_parking_cancels_staged_image(self):
        ws, data = await self.image_tui()
        await ws.send_bytes(data)
        await self.until(ws, "staged")
        await ws.send_json({"type": "visibility", "visible": False})
        await ws.send_json({"type": "visibility", "visible": True})
        await ws.send_json({"type": "paste"})
        await self.until(ws, "imageError")
        self.assertFalse((self.path.parent / "keys").exists())
        self.assertFalse(list(self.images.glob("clip-*.png")))

    async def test_image_staging_and_bracketed_path_without_enter(self):
        ws, data = await self.image_tui()
        keys = self.path.parent / "keys"
        await ws.send_bytes(b"bad PNG")
        self.assertEqual((await self.until(ws, "imageError"))["reason"], "upload")
        await ws.send_bytes(data)
        self.assertEqual((await self.until(ws, "staged"))["app"], "codex")
        self.assertFalse(keys.exists())
        (image,) = self.images.glob("clip-*.png")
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
            ws, data = await self.image_tui()
            await ws.send_bytes(data)
            await self.until(ws, "staged")
            await ws.send_json({"type": "input", "data": command})
            await self.until(ws, marker)
            await ws.send_json({"type": "paste"})
            await self.until(ws, "imageError")
            self.assertFalse((self.path.parent / "keys").exists())
            self.assertFalse(list(self.images.glob("clip-*.png")))
            await ws.close()

    async def test_image_cancel_and_disconnect(self):
        ws, data = await self.image_tui()
        await ws.send_bytes(data)
        await self.until(ws, "staged")
        await ws.send_json({"type": "cancelPaste"})
        await ws.send_json({"type": "paste"})
        await self.until(ws, "imageError")
        self.assertFalse(list(self.images.glob("clip-*.png")))

        await ws.send_bytes(data)
        await self.until(ws, "staged")
        await ws.close()
        async with asyncio.timeout(4):
            while list(self.images.glob("clip-*.png")):
                await asyncio.sleep(0.01)
        self.assertFalse((self.path.parent / "keys").exists())
