"""Exercise backpressure through the real gateway, host and private PTY."""

import asyncio
import socket
import sys
import tempfile
import unittest
import uuid
from contextlib import AsyncExitStack
from pathlib import Path

from aiohttp import WSMsgType

from ade.hc import HcClient
from tests.ade_fixture import ade_registry, host_at
from tests.ade_latency import BURST, PROGRAM, wait_ready
from tests.hc_fixture import isolated_hc
from tests.web_client import signed_in_client


class SlowViewer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.path = await self.enterAsyncContext(isolated_hc())
        self.hc = await self.enterAsyncContext(HcClient(self.path))
        self.host = await self.enterAsyncContext(AsyncExitStack())
        sock = await self.host.enter_async_context(
            host_at(self.root, self.path, profiles={})
        )
        self.registry = ade_registry(self.root, sock)
        self.client, self.headers = await signed_in_client(self, self.registry)
        row = await self.registry.ade["studio"].request(
            "terminals",
            {
                "action": "create",
                "key": str(uuid.uuid4()),
                "argv": [sys.executable, "-I", "-c", PROGRAM],
                "cwd": str(self.root),
            },
        )
        tid = row["id"]
        self.ref = {"session_id": "term:" + tid, "block_id": tid}
        async with asyncio.timeout(5):
            self.address = await wait_ready(self.hc, tid)

    async def event(self, ws, name):
        async for frame in ws:
            if frame.type == WSMsgType.TEXT and frame.json()["type"] == name:
                return frame.json()
        self.fail(f"Closed before {name}")

    async def open(self, owner, *, compress=0):
        ws = await self.client.ws_connect(
            "/api/studio/terminal",
            headers=self.headers,
            params=self.ref,
            compress=compress,
        )
        self.assertEqual(ws.compress, compress)
        ready = await self.event(ws, "ready")
        self.assertFalse(ready["writable"])
        self.assertEqual(ready["owner"], owner)
        return ws

    async def grant(self, ws):
        await ws.send_json(
            {
                "type": "access",
                "target": {"host": "studio", **self.ref},
                "epoch": 0,
                "enabled": True,
            }
        )
        self.assertTrue((await self.event(ws, "access"))["writable"])

    async def echo(self, ws, key, expected):
        await ws.send_json({"type": "input", "data": key})
        output = bytearray()
        while len(output) < len(expected):
            frame = await ws.receive_bytes()
            self.assertEqual(frame[:1], b"D")
            output.extend(frame[1:])
        self.assertTrue(output == expected, "Lost or repeated live output")

    async def test_stalled_size_owner_does_not_block_input_reattach_or_shutdown(self):
        async with asyncio.timeout(12):
            slow = await self.open("free")
            # Limit both TCP buffers so loopback cannot absorb the burst.
            # Leave this client unread through the entire host shutdown.
            (gateway,) = self.registry.clients["studio"]
            for ws, option in ((slow, socket.SO_RCVBUF), (gateway, socket.SO_SNDBUF)):
                ws.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, option, 32768)
            await self.grant(slow)
            await slow.send_json({"type": "fit", "cols": 100, "rows": 30})
            self.assertEqual((await self.event(slow, "owner"))["value"], "self")

            active = await self.open("other", compress=15)
            await self.grant(active)
            for _ in range(8):
                await self.echo(active, "~", BURST)
            await active.send_json({"type": "fit", "cols": 52, "rows": 18})
            await self.event(active, "occupied")
            await active.send_json({"type": "automatic", "data": "!"})
            await self.echo(active, "K", b"K")
            row = await self.hc.call("terminal.get", terminal=self.address)
            self.assertEqual((row["cols"], row["rows"]), (100, 30))

            fresh = await self.open("other")
            await self.echo(active, "Z", b"Z")
            self.assertEqual(await fresh.receive_bytes(), b"DZ")
            await fresh.close()
            await self.echo(active, "W", b"W")

            # A cancelled socket drain must not propagate into runner.cleanup.
            async with asyncio.timeout(3):
                result, message = await asyncio.gather(
                    self.host.aclose(), active.receive(), return_exceptions=True
                )
            self.assertIsNone(result)
            self.assertEqual(message.type, WSMsgType.CLOSE)
            row = await self.hc.call("terminal.get", terminal=self.address)
            self.assertEqual(row["state"], "live")
            async with host_at(self.root, self.path, profiles={}):
                recovered = await self.open("free")
                await self.grant(recovered)
                await self.echo(recovered, "R", b"R")
                await recovered.close()
