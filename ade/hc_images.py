"""Stage one private PNG per viewer. Only its path goes to the foreground TUI."""

import asyncio
import re
from contextlib import suppress
from pathlib import Path

import attachments
from ade.hc import PAINT_END, HcError


def _process(pid):
    # /proc/PID/stat wraps the command in parentheses, including spaces or ')'.
    name, _, fields = Path(f"/proc/{pid}/stat").read_bytes().rpartition(b") ")
    state = fields.split()
    if len(state) < 20:
        raise ValueError("invalid process record")
    # comm, tty_nr, tpgid, starttime
    return name.partition(b"(")[2].decode(), state[4], int(state[5]), state[19]


def _application(pid, name):
    # Node can label npm processes "MainThread" or "node-MainThread". Verify the
    # runtime and only consider its entry point, never arbitrary arguments.
    if name in ("node", "nodejs", "MainThread", "node-MainThread"):
        proc = Path(f"/proc/{pid}")
        if (proc / "exe").readlink().name not in ("node", "nodejs"):
            return None
        argv = (proc / "cmdline").read_bytes().split(b"\0", 2)
        name = Path(argv[0].decode()).name
        if name in ("node", "nodejs") and len(argv) > 1:
            name = Path(argv[1].decode()).name
    return attachments.supported_app(name, "")


def foreground(row):
    # hc samples the foreground about twice per second. A foreground app
    # could already have exited back to a shell with bracketed paste on.
    # Require the same live Linux tty and process group at the point of use.
    fg = row.get("foreground")
    if not fg or not re.fullmatch(r"t[0-9]+", row["address"]):
        return None
    pid = fg["pid"]
    try:
        _, tty, group, _ = _process(row["pid"])
        if group != pid or tty == b"0":
            return None
        name, current_tty, current_group, started = _process(pid)
        if current_group != group or current_tty != tty or name != fg["name"]:
            return None
        app = _application(pid, name)
        return (app, pid, started) if app else None
    except (OSError, ValueError):
        return None


async def recipient(hub):
    # hc 0.1.23 has no modes RPC. A fresh no-history observer resets modes,
    # replays the actual screen and terminates the paint with DECSET/DECRST
    # 9001. Read only that paint, never search arbitrary live output. Replace
    # this probe when hc exposes bracketed paste alongside foreground facts.
    async with asyncio.timeout(3):
        probe = await hub._hc.attach(hub.address, 80, 24, observe=True)
        try:
            row = probe.info["terminal"]
            hub._verify(row)
            paint = bytearray()
            async for kind, data in probe:
                if kind == "close" or len(paint) >= 4 << 20:
                    break
                if kind != "data":
                    continue
                offset = max(len(paint) - 7, 0)
                paint.extend(data)
                if match := PAINT_END.search(paint, offset):
                    end = match.start()
                    if paint.rfind(b"\x1b[?2004h", 0, end) > paint.rfind(
                        b"\x1b[?2004l", 0, end
                    ):
                        return foreground(row)
                    break
        finally:
            await probe.close()
    return None


def _discard(path):
    with suppress(OSError):
        Path(path).unlink(missing_ok=True)


class Clipboard:
    def __init__(self, viewer):
        self.viewer = viewer
        self.pending = self.upload = None
        self.grant = 0

    def cancel(self):
        self.grant += 1
        if self.pending:
            _discard(self.pending[1])
            self.pending = None

    async def close(self):
        self.cancel()
        if self.upload:
            # A thread may already be writing the private file. Let it
            # finish and remove the result even if the socket goes away.
            await asyncio.shield(self.upload)

    async def stage(self, data):
        if (
            not self.viewer.writable
            or not self.viewer.hub.image_root
            or self.pending
            or (self.upload and not self.upload.done())
        ):
            await self.viewer.ws.send_json({"type": "imageError"})
            return
        self.upload = asyncio.create_task(self._store(data, self.grant))

    async def _store(self, data, grant):
        viewer = self.viewer

        def allowed():
            return self.grant == grant and viewer.writable and not viewer.ws.closed

        path = None
        try:
            target = await recipient(viewer.hub)
            if not target:
                if allowed():
                    await viewer.ws.send_json({"type": "imageError"})
                return
            await asyncio.to_thread(attachments.verify, data)
            if not allowed():
                return
            path = await asyncio.to_thread(
                attachments.store_local, data, viewer.hub.image_root
            )
            if not path.isprintable():
                raise ValueError("unsafe paste path")
            if allowed():
                self.pending = target, path
                path = None
                await viewer.ws.send_json({"type": "staged", "app": target[0]})
        except (OSError, ValueError, HcError):
            if allowed():
                with suppress(OSError):
                    await viewer.ws.send_json(
                        {"type": "imageError", "reason": "upload"}
                    )
        finally:
            if path:
                _discard(path)

    async def paste(self):
        if self.pending:
            target, path = self.pending
            self.pending = None
            data = b"\x1b[200~" + path.encode() + b"\x1b[201~"
            if await self.viewer.hub.write(self.viewer, data, target=target):
                await self.viewer.ws.send_json({"type": "pasted", "app": target[0]})
                return
            _discard(path)
        await self.viewer.ws.send_json({"type": "imageError"})
