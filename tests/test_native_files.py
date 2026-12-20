import asyncio
import io
import tarfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import WSMsgType

import native_files as nf


class Transfers(unittest.IsolatedAsyncioTestCase):
    def test_literal_file(self):
        self.assertEqual(nf.literal("~/中文/test 1.txt"), "test 1.txt")
        for path in (
            "/",
            "",
            "~",
            "/tmp/",
            "/etc/*",
            "/tmp/a[0]",
            "/tmp/a?",
            "file.txt",
            "/tmp/../etc/passwd",
            "/tmp/a\n",
            "/proc/self/environ",
            "/dev/zero",
            "/sys/kernel/test",
        ):
            with self.assertRaises(ValueError, msg=path):
                nf.literal(path)

    def test_only_the_requested_regular_file(self):
        def archive(*names, kind=tarfile.REGTYPE):
            buf = io.BytesIO()
            with tarfile.open(mode="w", fileobj=buf) as tar:
                for name in names:
                    entry = tarfile.TarInfo(name)
                    entry.type = kind
                    tar.addfile(entry)
            return buf

        nf.check_archive(archive("a"), "a", 0)
        for buf in (
            archive("b"),
            archive("../a"),
            archive("a", "b"),
            archive("a", kind=tarfile.SYMTYPE),
            archive("a", kind=tarfile.LNKTYPE),
            archive("a", kind=tarfile.DIRTYPE),
        ):
            with self.assertRaises(ValueError):
                nf.check_archive(buf, "a", 0)

    async def test_abort_and_revoke_before_commit(self):
        header = {"action": "upload", "path": "~/f", "size": 3}
        for final in ("cancel", "commit", ""):
            ws = AsyncMock()
            ws.receive.side_effect = [
                SimpleNamespace(type=WSMsgType.BINARY, data=b"abc"),
                SimpleNamespace(type=WSMsgType.TEXT, data=final),
            ]
            with patch("native_files.commit") as save:
                await nf.upload(
                    ws, None, header, iter([True, final != "commit"]).__next__
                )
                save.assert_not_called()

    async def test_size_and_mkdir_rejected(self):
        for action, code in (("upload", 413), ("mkdir", 403)):
            ws = AsyncMock()
            await nf.upload(
                ws,
                None,
                {
                    "path": "~/f",
                    "action": action,
                    "size": nf.LIMIT + 1 if action == "upload" else 0,
                },
                lambda: True,
            )
            ws.send_json.assert_awaited_once_with({"error": code})

    async def test_progress_stops_on_cancel_or_revocation(self):
        ws = AsyncMock()
        async with nf.monitor(ws, lambda: True) as report:
            await report("receive", 0, nf.LIMIT)
            await report("receive", 100, nf.LIMIT)
            ws.send_json.assert_awaited_once_with(
                {"phase": "receive", "bytes": 0, "total": nf.LIMIT}
            )
            await asyncio.sleep(0)
            with self.assertRaises(PermissionError):
                await report("receive", nf.CHUNK, nf.LIMIT)
        async with nf.monitor(ws, lambda: False) as report:
            with self.assertRaises(PermissionError):
                await report("send", 0, 0)

    async def test_bad_stream(self):
        for kind, data in [
            (WSMsgType.CLOSE, 1006),
            (WSMsgType.BINARY, b"extra"),
            (WSMsgType.TEXT, "bad"),
        ]:
            ws = AsyncMock()
            ws.receive.return_value = SimpleNamespace(type=kind, data=data)
            with self.assertRaises(ConnectionError):
                await nf.finish(ws)
