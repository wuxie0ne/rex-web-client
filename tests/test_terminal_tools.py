"""Protocol edge cases for read-only tools, event filtering and stream recovery."""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from aiohttp import WSMsgType, web

import activity
import server
from pane_control import PaneControl
from rexapi import PROTO, TERM, Rex, TerminalGone, attach, frames
from terminal_tools import (
    capture,
    directory,
    inspect_terminal,
    read_blob,
    safe_ports,
    validated_path,
)

REF = {"session_id": "session:test", "block_id": "block:test"}


class Tools(unittest.IsolatedAsyncioTestCase):
    async def test_unicode_history_cursor_and_stable_id(self):
        r = AsyncMock()
        r.call.side_effect = [
            {"content": "中", "id": 93, "total": 8, "eof": False},
            {"data": "😀", "id": 93, "total": 8, "eof": False},
            {"data": "a", "id": 93, "total": 8, "eof": True},
        ]
        self.assertEqual(await capture(r, REF, "text"), "中😀a".encode())
        self.assertEqual(
            [
                (c.kwargs["args"]["id"], c.kwargs["args"]["offset"])
                for c in r.call.await_args_list[1:]
            ],
            [(93, 3), (93, 7)],
        )
        with self.assertRaises(web.HTTPBadRequest):
            await capture(r, REF, "invalid")

    async def test_incomplete_or_oversized_history(self):
        r = AsyncMock()
        for blob in [0, -1, None, True]:
            with self.subTest(blob=blob), self.assertRaises(ValueError):
                await read_blob(r, REF, blob)
        r.call.assert_not_called()
        for flags in [{"eof": False}, {"truncated": True}]:
            r.call.return_value = {"content": "partial", **flags}
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                await capture(r, REF, "text")
        for result in [
            {"data": "x", "id": 3, "total": 1, "eof": True},
            {"data": "x", "id": 1, "total": 2, "eof": True},
            {"data": "", "id": 1, "total": 1, "eof": False},
        ]:
            r.call.return_value = result
            with self.subTest(result=result), self.assertRaises(ValueError):
                await read_blob(r, REF, 1)
        r.call.return_value = {"data": "中", "id": 1, "total": 3, "eof": True}
        with self.assertRaises(web.HTTPRequestEntityTooLarge):
            await read_blob(r, REF, 1, limit=2)

    async def test_port_metadata_and_no_resume_command(self):
        payload = {
            "processes": [
                {
                    "pid": 4,
                    "script": "/tmp/serve.py",
                    "argv": ["private"],
                    "env": "private",
                    "cwd": "/a",
                }
            ],
            "ports": [
                {"pid": 4, "protocol": "tcp", "address": "::1", "port": 8080},
                {"protocol": "tcp", "address": "example.test", "port": 8080},
                {"protocol": "udp", "address": "0.0.0.0", "port": 53},
                {"protocol": "tcp", "address": "127.0.0.1", "port": 65536},
                {"protocol": "tcp", "address": "127.0.0.1", "port": True},
            ],
            "status": "partial",
        }
        public = safe_ports(payload)
        self.assertEqual(
            public,
            {
                "ports": [
                    {"port": 8080, "address": "::1", "name": "serve.py", "cwd": "/a"}
                ],
                "partial": True,
            },
        )
        text = json.dumps(payload)
        r = AsyncMock()
        r.call.side_effect = [
            {"id": 1, "truncated": True},
            {"id": 1, "data": text, "total": len(text), "eof": True},
            {"records": [{"chosen": True, "command": "private"}]},
        ]
        self.assertEqual(await inspect_terminal(r, REF), {**public, "resumable": True})
        r.call.side_effect = [
            RuntimeError("method_not_found"),
            RuntimeError("method_not_found"),
        ]
        self.assertEqual(await inspect_terminal(r, REF), {})

    async def test_paths_are_literal(self):
        for invalid in ["../x", "~/a/../b", "/a//b", "/a\0", "relative", "./", 42]:
            with self.subTest(invalid=invalid), self.assertRaises(web.HTTPBadRequest):
                validated_path(invalid)
        for path in ["/proc", "/sys/kernel", "/dev/null"]:
            with self.subTest(path=path), self.assertRaises(web.HTTPForbidden):
                validated_path(path)
        for path in ["/", "~", "~/src", "/space /项目", "/procurement", ""]:
            self.assertEqual(validated_path(path), path)

        r = AsyncMock()
        r.call.return_value = {
            "status": "ok",
            "path": "/base",
            "truncated": True,
            "entries": [
                {"name": "b", "file": True},
                {"name": "c"},
                {"name": "B/invalid"},
                {"name": "A", "file": True},
                {"name": ".."},
            ],
        }
        data = await directory(r, REF, "", "prefix")
        self.assertTrue(data["truncated"])
        self.assertEqual([e["name"] for e in data["items"]], ["c", "A", "b"])
        self.assertEqual(r.call.await_args.kwargs["args"]["prefix"], "prefix")
        r.call.return_value = {"status": "missing"}
        with self.assertRaises(web.HTTPNotFound):
            await directory(r, REF, "/missing")

    async def test_capability_whitelist(self):
        r = AsyncMock()
        r.call.return_value = {
            "creators": [
                {
                    "name": TERM,
                    "api": {"methods": {"unknown": {}, "set_theme": {}, "ports": {}}},
                }
            ]
        }
        self.assertEqual(
            await activity.terminal_capabilities(r), ["ports", "set_theme"]
        )
        r.call.side_effect = RuntimeError("method_not_found")
        self.assertIsNone(await activity.terminal_capabilities(r))

    def test_ephemeral_signals(self):
        watch = activity.Watch()
        for kind in ["desktop_notification", "bell"]:
            watch.signal("block", kind, {"title": "private", "body": "private"})
        watch.signal(
            "block",
            "ports_changed",
            {"ports": [{"protocol": "tcp", "address": "private"}]},
        )
        watch.signal("block", "progress_report", {"state": "set", "progress": 40})
        metadata = watch.signals["block"]
        self.assertEqual(metadata["progress"], {"state": "set", "progress": 40})
        self.assertEqual(metadata["ports"], 1)
        self.assertNotIn("private", json.dumps(metadata))
        watch.signal("block", "progress_report", {"state": "set", "progress": True})
        self.assertEqual(metadata["progress"], {"state": "set"})
        watch.signal("block", "progress_report", {"state": "remove"})
        self.assertNotIn("progress", metadata)
        watch.invalidate(
            {
                "type": "block_event",
                "payload": {"block_id": "block", "name": "child_exited"},
            }
        )
        self.assertFalse(watch.signals)


class Streams(unittest.IsolatedAsyncioTestCase):
    async def test_bootstrap_binds_a_visible_ticket_only(self):
        sid, bid = REF.values()
        view = {
            "session_id": sid,
            "windows": [
                {"layers": [{"blocks": [{"creator_name": TERM, "block_id": bid}]}]}
            ],
        }
        ticket = {
            **REF,
            "data_ref_id": "terminal",
            "ticket": "ok",
            "subprotocol": PROTO,
        }
        r = Rex("unused")
        r.call = AsyncMock(
            return_value={
                "client_id": "one",
                "attached_sessions": [{"view": view}],
                "data_tickets": [
                    {**ticket, "session_id": "wrong"},
                    {**ticket, "block_id": "wrong"},
                    {**ticket, "subprotocol": "wrong"},
                    ticket,
                ],
            }
        )
        self.assertEqual(await attach(r, sid, bid, issue_ticket=True), REF)
        self.assertEqual(r.call.await_count, 1)
        self.assertEqual((r.client_id, r.ticket), ("one", "ok"))
        with self.assertRaises(TerminalGone):
            await attach(r, sid, "other", issue_ticket=True)
        self.assertIsNone(r.ticket)
        r.call.side_effect = [
            RuntimeError("method_not_found"),
            {"view": view, "client_id": "two"},
        ]
        self.assertEqual(await attach(r, sid, bid, issue_ticket=True), REF)
        self.assertEqual(r.client_id, "two")
        self.assertEqual(r.call.await_args, call("session.attach", session_id=sid))
        r.call.side_effect = RuntimeError("permission_denied")
        with self.assertRaisesRegex(RuntimeError, "permission_denied"):
            await attach(r, sid, bid, issue_ticket=True)

    async def asyncSetUp(self):
        self.prefix = b"\x1b_rex1;19;"
        self.snapshot = (
            b"GHOSTSNP" + self.prefix + b'{"type":"resize","cols":50,"rows":20}\x1b\\'
        )
        self.r = Rex("unused")
        self.r.resume = b"token"
        self.r.reader = asyncio.get_running_loop().create_future()

    def socket(self, *chunks, code=1006, kind=WSMsgType.CLOSED):
        s = AsyncMock()
        s.close_code = code
        s.receive.side_effect = [
            SimpleNamespace(type=WSMsgType.BINARY, data=c) for c in chunks
        ] + [SimpleNamespace(type=kind, data=code)]
        return s

    async def test_resume_in_middle_of_an_apc(self):
        first = self.snapshot + "识".encode() + self.prefix[:5]
        second = (
            self.prefix[5:]
            + b'{"type":"resize","cols":51,"rows":24}\x1b\\'
            + "别".encode()
        )
        a, b = self.socket(first), self.socket(second, code=1000)
        self.r.stream = AsyncMock(side_effect=[(a, self.prefix), (b, self.prefix)])
        events = []
        with self.assertRaises(ConnectionError):
            async for kind, value in frames(self.r, REF):
                events.append((kind, value))
        self.assertEqual(
            self.r.stream.await_args_list, [call(REF), call(REF, len(first))]
        )
        self.assertEqual(
            [k for k, v in events],
            [
                "resize",
                "snapshot",
                "output",
                "interrupted",
                "resumed",
                "resize",
                "output",
            ],
        )
        self.assertEqual(
            b"".join(v for k, v in events if k == "output").decode(), "识别"
        )
        self.assertEqual(events[-2][1]["rows"], 24)
        a.close.assert_awaited_once()
        b.close.assert_awaited_once()

    async def test_do_not_resume_protocol_errors_or_incomplete_snapshots(self):
        for sock in [
            self.socket(self.snapshot, kind=WSMsgType.TEXT),
            self.socket(b"GHOSTSNP"),
            self.socket(self.snapshot, code=1008),
        ]:
            self.r.stream = AsyncMock(return_value=(sock, self.prefix))
            with self.assertRaises((ValueError, ConnectionError)):
                async for kind, value in frames(self.r, REF):
                    self.assertNotEqual(kind, "interrupted")
            self.r.stream.assert_awaited_once_with(REF)

    async def test_changed_nonce_forces_a_new_snapshot(self):
        self.r.stream = AsyncMock(
            side_effect=[
                (self.socket(self.snapshot), self.prefix),
                (self.socket(), b"\x1b_rex1;20;"),
            ]
        )
        with self.assertRaisesRegex(ValueError, "stream changed"):
            async for kind, value in frames(self.r, REF):
                self.assertNotEqual(kind, "resumed")


class Permissions(unittest.IsolatedAsyncioTestCase):
    async def test_in_flight_messages_during_and_after_resume(self):
        r, ws = AsyncMock(), AsyncMock()
        r.reader = asyncio.get_running_loop().create_future()
        incoming = asyncio.Queue()
        granted, received, written = asyncio.Event(), asyncio.Event(), asyncio.Event()
        access = {"type": "access", "target": {"host": "C", **REF}, "enabled": True}

        async def stream(*args):
            yield "snapshot", b"fixture"
            await granted.wait()
            yield "interrupted", {}
            await received.wait()
            yield "resumed", {}
            await written.wait()
            yield "child_exited", {}

        async def respond(message):
            if message["type"] == "ready":
                incoming.put_nowait(access)
            if message["type"] == "access":
                granted.set()
            if message["type"] == "interrupted":
                incoming.put_nowait({"type": "input", "data": "before"})
            if message["type"] == "resumed":
                for item in (
                    {"type": "theme", "scheme": "light"},
                    {"type": "fit", "rows": 24, "cols": 80},
                    access,
                    {"type": "input", "data": "stale"},
                    {**access, "epoch": message["epoch"]},
                    {"type": "input", "data": "fresh"},
                ):
                    incoming.put_nowait(item)

        async def receive():
            item = await incoming.get()
            if item.get("data") == "before":
                received.set()
            return SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps(item))

        ws.receive.side_effect = receive
        ws.send_json.side_effect = respond
        r.call.side_effect = lambda *args, **kwargs: written.set()
        with (
            patch.object(server, "attach", AsyncMock(return_value=REF)),
            patch.object(server, "frames", stream),
        ):
            await asyncio.wait_for(
                server.bridge(ws, r, "C", REF["session_id"], REF["block_id"]), 2
            )
        r.call.assert_awaited_once_with(TERM + ".write", **REF, args={"data": "fresh"})

    async def test_a_queued_grant_expires_when_the_stream_is_interrupted(self):
        ws, r = AsyncMock(), AsyncMock()
        control = PaneControl(ws, r, REF)
        control.ready = True
        await control.access({"enabled": True})
        self.assertTrue(control.writable)
        control.set_theme("light")
        await control.interrupt()
        self.assertFalse(control.ready or control.writable or control.theme)
        control.ready = True
        await control.access({"enabled": True, "epoch": 0})
        self.assertFalse(control.writable)
        await control.access({"enabled": True, "epoch": 1})
        self.assertTrue(control.writable)
        r.call.assert_not_called()

    async def test_ownership_does_not_enable_input(self):
        ws, r = AsyncMock(), AsyncMock()
        r.client_id = "test"
        control = PaneControl(ws, r, REF)
        event = {
            "type": "block_owner_changed",
            "payload": {"block_id": "other", "owner": "test"},
        }
        control.event(event)
        self.assertEqual(control.owner, "free")
        event["payload"]["block_id"] = REF["block_id"]
        control.event({"type": "session_event", "payload": {"event": event}})
        self.assertEqual(control.owner, "self")
        self.assertFalse(control.writable)
        r.call.return_value = {"blocks": [{"owner": "other"}]}
        await control.release()
        self.assertEqual(control.owner, "other")
        self.assertFalse(control.writable)
