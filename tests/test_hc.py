"""herdr-core generation 1 transport, including failures a real PTY can't schedule."""

import asyncio
import json
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

from ade.hc import HcClient, HcError
from ade.hc_images import foreground
from tests.hc_fixture import isolated_hc


class HcIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = await self.enterAsyncContext(isolated_hc())
        self.hc = await self.enterAsyncContext(HcClient(self.path))

    async def run_terminal(self, *argv):
        row = await self.hc.call(
            "terminal.run",
            argv=argv,
            cwd=str(self.path.parent),
            no_parent=True,
            size=[81, 29],
            labels={"id": "test-only"},
        )
        return row["address"]

    async def test_events_grid_permissions_and_detach(self):
        async with asyncio.timeout(6):
            events = await self.hc.subscribe()
            self.assertFalse(events.info["terminals"])
            terminal = await self.run_terminal("/bin/cat")
            created = (await anext(events))["params"]
            self.assertEqual(created["type"], "created")
            self.assertEqual(created["terminal"], terminal)
            self.assertGreater(created["seq"], events.info["seq"])

            writer = await self.hc.attach(terminal, 90, 32)
            self.assertEqual((await anext(writer))[0], "data")
            self.assertTrue(writer.automatic_input)
            view = await self.hc.attach(terminal, 60, 20, observe=True)
            self.assertEqual(await anext(view), ("resize", (90, 32)))
            self.assertEqual((await anext(view))[0], "data")
            with self.assertRaises(PermissionError):
                await view.write(b"never type")
            with self.assertRaises(PermissionError):
                await view.resize(52, 12)
            await writer.facts({"bg": "#202020"})
            await writer.focus(True)
            await writer.resize(112, 36)
            self.assertEqual(await anext(view), ("resize", (112, 36)))
            self.assertTrue((await anext(view))[1].startswith(b"\x18\x1b["))
            await view.close()
            await writer.close()
            with self.assertRaises(ConnectionError):
                await writer.write(b"stale")
            row = await self.hc.call("terminal.get", terminal=terminal)
            self.assertEqual(row["state"], "live")
            await self.hc.call("terminal.kill", terminal=terminal)
            await self.hc.call("terminal.rm", terminal=terminal)
            with self.assertRaises(HcError) as missing:
                await self.hc.call("terminal.get", terminal=terminal)
            self.assertEqual(missing.exception.kind, "not_found")
            await events.close()

    async def test_credit_and_unread_viewer_do_not_block_other_channels(self):
        # More than two full windows. A second viewer intentionally consumes
        # no frames, while this writer consumes all bytes and receives an exit.
        terminal = await self.run_terminal(
            "/bin/sh",
            "-c",
            r"read a; head -c 600000 /dev/zero | tr '\000' x; echo done; read b; exit 23",
        )
        async with asyncio.timeout(8):
            writer = await self.hc.attach(terminal, 81, 29)
            await anext(writer)
            stalled = await self.hc.attach(terminal, 81, 29, observe=True)
            await writer.write(b"start\r")
            data = bytearray()
            while b"done" not in data:
                kind, part = await anext(writer)
                self.assertEqual(kind, "data")
                data.extend(part)
            self.assertEqual(data.count(b"x"), 600000)
            row, snapshot = await asyncio.gather(
                self.hc.call("terminal.get", terminal=terminal),
                self.hc.call("terminal.list", all=True),
            )
            self.assertEqual(row["address"], snapshot["terminals"][0]["address"])
            await writer.write(b"end\r")
            final = [frame async for frame in writer][-1]
            self.assertEqual(final[0], "close")
            self.assertEqual(final[1]["exit_code"], 23)
            await stalled.close()

    async def test_node_image_recipient_uses_only_the_script_name(self):
        if not sys.platform.startswith("linux") or not shutil.which("node"):
            self.skipTest("requires Linux and Node")
        for entry in ("pi", "unrelated"):
            script = self.path.parent / entry
            script.write_text(
                "#!/usr/bin/env node\nprocess.stdin.resume(); process.stdout.write('READY');"
            )
            script.chmod(0o700)
            terminal = await self.run_terminal(str(script), "pi")
            async with asyncio.timeout(4):
                while True:
                    row = await self.hc.call("terminal.get", terminal=terminal)
                    if row.get("foreground"):
                        break
                    await asyncio.sleep(0.05)
            if entry == "pi":
                self.assertEqual(foreground(row)[0], "pi")
            else:
                self.assertIsNone(foreground(row))


def frame(channel, kind, data=b""):
    return struct.pack("<IBI", channel, kind, len(data)) + data


def reply(number, **result):
    return frame(0, 0, json.dumps({"id": number, "result": result}).encode())


class HcWire(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.peers = []

        def connected(reader, writer):
            self.peers.append((reader, writer))
            writer.write(b'{"id":0,"result":{"generation":1,"framed":true}}\n')
            self.addCleanup(writer.close)

        path = root / "test.sock"
        await self.enterAsyncContext(await asyncio.start_unix_server(connected, path))
        self.hc = await self.enterAsyncContext(HcClient(path))
        self.reader, self.writer = self.peers[0]
        hello = json.loads(await self.reader.readline())
        self.assertEqual(hello["method"], "hello")
        self.assertEqual(hello["params"], {"framed": True, "generation": 1})

    async def receive(self):
        async with asyncio.timeout(3):
            ch, kind, size = struct.unpack("<IBI", await self.reader.readexactly(9))
            return ch, kind, await self.reader.readexactly(size)

    async def request(self, method):
        ch, kind, data = await self.receive()
        self.assertEqual((ch, kind), (0, 0))
        msg = json.loads(data)
        self.assertEqual(msg["method"], method)
        return msg["id"]

    async def test_cancelled_attach_detaches_late_viewer(self):
        call = asyncio.create_task(self.hc.attach("t1", 80, 24))
        number = await self.request("terminal.attach")
        call.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await call
        self.writer.write(reply(number, channel=4) + frame(4, 0, b"paint"))
        self.assertEqual(await self.receive(), (4, 2, b""))
        self.writer.write(frame(4, 2))

    async def test_cancelled_large_request_never_hangs_teardown(self):
        async with asyncio.timeout(3), HcClient(self.hc.path) as blocked:
            self.peers[-1][1].transport.pause_reading()
            request = asyncio.create_task(blocked.call("noop", payload="x" * (2 << 20)))
            await asyncio.sleep(0)
            request.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await request

    async def test_coalesced_paint_and_exit_survive_rpc_wakeup(self):
        call = asyncio.create_task(self.hc.attach("t1", 80, 24))
        number = await self.request("terminal.attach")
        self.writer.write(
            reply(number, channel=7)
            + frame(7, 0, b"paint")
            + frame(7, 2, b'{"exit_code":0}')
        )
        async with asyncio.timeout(3):
            stream = await call
            self.assertEqual(
                [event async for event in stream],
                [("data", b"paint"), ("close", {"exit_code": 0})],
            )

    async def test_observer_negotiates_grid_per_attach_and_preserves_byte_order(self):
        for advertised, accepted, ordered in [
            (False, True, False),  # A reply alone cannot enable a new frame.
            (True, False, False),  # A relay can still require legacy RESIZE.
            (True, True, True),
        ]:
            with self.subTest(advertised=advertised, accepted=accepted):
                self.hc.features = {"resize_notifications"}
                if advertised:
                    self.hc.features.add("size_control")
                call = asyncio.create_task(
                    self.hc.attach("t1", 80, 24, observe=True, reflow=True)
                )
                _, _, body = await self.receive()
                msg = json.loads(body)
                self.assertTrue(msg["params"]["resize_notifications"])
                self.assertEqual("size_control" in msg["params"], advertised)
                old = frame(8, 3, struct.pack("<HH", 72, 18))
                new = frame(8, 7, struct.pack("<HHB", 101, 36, 1))
                self.writer.write(
                    reply(msg["id"], channel=8, size_control=accepted)
                    + (new if ordered else new + old)
                    + frame(8, 0, b"paint")
                    + (frame(8, 7, struct.pack("<HHB", 92, 26, 0)) if ordered else old)
                    + frame(8, 0, b"output")
                    + frame(8, 2, b'{"reason":"size_control_lost"}')
                )
                async with asyncio.timeout(3):
                    stream = await call
                    self.assertIs(stream.size_control, ordered)
                    with self.assertRaises(PermissionError):
                        await stream.write(b"read only")
                    self.assertEqual(
                        [event async for event in stream],
                        [
                            ("resize", (101, 36) if ordered else (72, 18)),
                            ("data", b"paint"),
                            ("resize", (92, 26) if ordered else (72, 18)),
                            ("data", b"output"),
                            ("close", {"reason": "size_control_lost"}),
                        ],
                    )

    async def test_live_batch_preserves_grid_order_and_returns_exact_credit(self):
        call = asyncio.create_task(self.hc.attach("t1", 80, 24, observe=True))
        number = await self.request("terminal.attach")
        self.writer.write(
            reply(number, channel=7)
            + frame(7, 0, b"paint")
            + frame(7, 0, b"one")
            + frame(7, 0, b"two")
            + frame(7, 3, struct.pack("<HH", 81, 25))
            + frame(7, 0, b"three")
        )
        stream = await call
        self.assertEqual(await anext(stream), ("data", b"paint"))
        stream.batch_data = True
        self.assertEqual(await anext(stream), ("data", b"onetwo"))
        self.assertEqual(await self.receive(), (7, 1, struct.pack("<I", 5)))
        self.assertEqual(await anext(stream), ("resize", (81, 25)))
        self.assertEqual(await self.receive(), (7, 1, struct.pack("<I", 6)))
        self.writer.write(frame(7, 2))
        self.assertEqual(await anext(stream), ("data", b"three"))
        self.assertEqual(await anext(stream), ("close", {}))

    async def test_malformed_size_control_before_paint(self):
        self.hc.features = {"size_control"}
        call = asyncio.create_task(
            self.hc.attach("t1", 80, 24, observe=True, reflow=True)
        )
        number = await self.request("terminal.attach")
        self.writer.write(
            reply(number, channel=7, size_control=True) + frame(7, 7, b"1234")
        )
        with self.assertRaisesRegex(ConnectionError, "size notice"):
            await anext(await call)

    async def test_split_utf8_subscription_and_no_retry_on_break(self):
        call = asyncio.create_task(self.hc.subscribe())
        number = await self.request("events.subscribe")
        first = '{"event":"分'.encode()
        self.writer.write(
            frame(6, 0, first[:-1])
            + reply(number, channel=6)
            + frame(6, 0, first[-1:] + b'"}\n{"seq":2}\n')
        )
        async with asyncio.timeout(3):
            events = await call
            self.assertEqual(await anext(events), {"event": "分"})
            self.assertEqual(await anext(events), {"seq": 2})
            call = asyncio.create_task(self.hc.call("terminal.run"))
            self.assertEqual((await self.receive())[:2], (6, 1))
            await self.request("terminal.run")
            self.writer.close()
            with self.assertRaises(ConnectionError):
                await call
            with self.assertRaises(ConnectionError):
                await anext(events)
            with self.assertRaises(ConnectionError):
                await self.hc.call("terminal.list")
            self.assertEqual(len(self.peers), 1)
