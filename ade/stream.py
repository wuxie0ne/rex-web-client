"""One hc terminal, independently authorized Web viewers and one typing grid."""

import asyncio
import json
from contextlib import AsyncExitStack, suppress

from aiohttp import web

import attachments
from ade import hc_images
from ade.hc import PAINT_END, HcClient, HcError

# hc 0.1.23 resets the PTY to its headless grid (normally 200x120) when
# the last writer leaves. Cover a browser reconnect without issuing a resize
# from a read-only viewer. A negotiated size_control stream retains the grid
# on detach. Remove the timer once legacy cores no longer need support.
RECONNECT_GRACE = 6


class Hub:
    """hc associates typing with sizing, while Web clients can type without
    taking the desktop's size. Observe each screen separately, and route all
    authorized Web input through one lazy writer with the chosen grid.
    """

    def __init__(
        self,
        hc_socket,
        address,
        terminal_id,
        *,
        host_instance,
        image_root=None,
        on_idle=None,
    ):
        self.socket = hc_socket
        self.address = address
        self.terminal_id = terminal_id
        self.host_instance = host_instance
        self.image_root = image_root
        self._viewers = {}
        self.owner = None
        self._lock = asyncio.Lock()
        self._stack = AsyncExitStack()
        self._hc = self._writer = self._drain = None
        self._writer_size = None
        self._on_idle = on_idle
        self._expiry = None
        self._stopping = False

    @property
    def empty(self):
        return not self._viewers

    def resume_blocker(self, viewer, instance):
        if instance != self.host_instance:
            return "host_changed"
        # A local-input viewer has a connection capability even while its
        # page is locked. Only legacy grants count for legacy resume checks.
        if any(
            v is not viewer and not v.local_input and v.active for v in self._viewers
        ):
            return "other_writer"
        return None

    def _verify(self, record):
        if (
            record.get("address") != self.address
            or (record.get("labels") or {}).get("ade.id") != self.terminal_id
        ):
            raise HcError("not_found")

    async def _observe(self):
        async with self._lock:
            if self._stopping:
                raise ConnectionError("ADE host stopping")
            if self._drain and self._drain.done():
                await self._disconnect()
            if self._hc is None:
                self._hc = await self._stack.enter_async_context(HcClient(self.socket))
            stream = await self._hc.attach(
                self.address, 80, 24, observe=True, history=1000, reflow=True
            )
            try:
                self._verify(stream.info["terminal"])
                if not (stream.size_control or stream.info.get("resize_notifications")):
                    raise HcError("incompatible")
                return stream
            except BaseException:
                await stream.close()
                raise

    async def _current_size(self):
        record = await self._hc.call("terminal.get", terminal=self.address)
        self._verify(record)
        return record["cols"], record["rows"]

    async def _connect_writer(self):
        # Join at the real size even when a phone is first to send a reply.
        self._writer_size = await self._current_size()
        writer = await self._hc.attach(self.address, *self._writer_size, resumed=True)
        try:
            self._verify(writer.info["terminal"])
        except HcError:
            await writer.close()
            raise
        self._writer = writer
        self._drain = asyncio.create_task(self._discard_output(writer))

    @staticmethod
    async def _discard_output(writer):
        # The typing channel gets its own copy of output, with flow control.
        async for _ in writer:
            pass

    def _set_owner(self, owner):
        if self.owner is not owner:
            self.owner = owner
            for viewer in self._viewers:
                viewer.changed.set()

    def release(self, viewer):
        if self.owner is viewer:
            self._set_owner(None)

    def observed_size(self, size):
        # A native viewer may have resized the PTY. Web observers consume
        # their queues at different rates, so confirm the latest grid once
        # before typing instead of trusting the last notification to arrive.
        if size != self._writer_size:
            self._writer_size = None

    async def write(self, viewer, data, automatic=False, *, target=None):
        async with self._lock:
            if self._stopping or not viewer.active:
                return False
            if automatic:
                # Only one renderer answers terminal queries, and only if
                # hc can keep these replies distinct from human keystrokes.
                chosen = self.owner or next(
                    (v for v in self._viewers if v.active), None
                )
                if chosen is not viewer or "automatic_input" not in self._hc.features:
                    return False
            if not self._writer:
                await self._connect_writer()
            elif not automatic and self._writer_size is None:
                self._writer_size = await self._current_size()
                await self._writer.resize(*self._writer_size)
            if automatic and not self._writer.automatic_input:
                return False
            if target and await hc_images.recipient(self) != target:
                return False
            if viewer.active:
                await self._writer.write(data, automatic=automatic)
                return True
            return False

    async def resize(self, viewer, msg):
        cols, rows = msg.get("cols"), msg.get("rows")
        if not (
            type(cols) is int
            and type(rows) is int
            and 10 <= cols <= 600
            and 3 <= rows <= 240
        ):
            raise ValueError("size")
        async with self._lock:
            if self._stopping or not viewer.active:
                return
            if self.owner in (None, viewer) or msg["type"] == "take":
                if not self._writer:
                    await self._connect_writer()
                if viewer.active:
                    self._writer_size = cols, rows
                    await self._writer.resize(cols, rows)
                    self._set_owner(viewer)
                return
        await viewer.ws.send_json({"type": "occupied"})

    def _cancel_expiry(self):
        if self._expiry:
            self._expiry.cancel()
            self._expiry = None

    async def _expire(self, drain):
        # A dead core or exited terminal needs no grace. Waiting on the
        # existing drain never sends input, focus changes or size requests.
        await asyncio.wait((drain,), timeout=RECONNECT_GRACE)
        async with self._lock:
            if self._expiry is asyncio.current_task() and self.empty:
                self._expiry = None
                await self._disconnect()

    async def _disconnect(self):
        # The peer may drop the socket and cancel the handler during teardown.
        # A new viewer must never inherit a partially closed core connection.
        stack, self._stack = self._stack, AsyncExitStack()
        drain = self._drain
        self._hc = self._writer = self._drain = None
        if drain:
            drain.cancel()
        try:
            await stack.aclose()
        finally:
            if drain:
                await asyncio.gather(drain, return_exceptions=True)
            if self.empty and self._on_idle:
                self._on_idle(self)

    async def shutdown(self):
        self._stopping = True
        self._cancel_expiry()
        sockets = [v.ws for v in self._viewers if v.ws.prepared]
        # At shutdown an unread viewer can pin aiohttp's drain indefinitely.
        # Cancelling its sender can also cancel a close awaiting the same drain.
        # Queue the closing frame and let reconnect repaint from the core.
        await asyncio.gather(*(ws.close(code=1001, drain=False) for ws in sockets))
        async with self._lock:
            await self._disconnect()

    async def serve(self, request):
        viewer = Viewer(
            self,
            initial_write=request.query.get("write") == self.terminal_id,
            local_input=request.query.get("local_input") == self.terminal_id,
        )
        self._viewers[viewer] = None
        self._cancel_expiry()
        ws = viewer.ws
        stream = None
        code = 1000
        try:
            await ws.prepare(request)
            stream = await self._observe()
            await viewer.run(stream)
        except (PermissionError, ValueError, TypeError, KeyError, RecursionError):
            code = 1008
        except (HcError, OSError):
            # The PTY can change between listing and attach. Let the next
            # handshake recheck its ID and fetch a completed capture, if any.
            # Only the observer's explicit exit event confirms an exit here.
            code = 1011
        finally:
            viewer.writable = False
            self.release(viewer)
            if stream:
                with suppress(OSError):
                    await stream.close()
            async with self._lock:
                del self._viewers[viewer]
                if self.empty:
                    if (
                        not self._stopping
                        and not (stream and stream.size_control)
                        and self._drain
                        and not self._drain.done()
                    ):
                        self._expiry = asyncio.create_task(self._expire(self._drain))
                    else:
                        await self._disconnect()
            if ws.prepared:
                await ws.close(code=code)
        return ws


class Viewer:
    def __init__(self, hub, *, initial_write, local_input):
        self.hub = hub
        self.local_input = local_input
        self.initial_write = initial_write or local_input
        self.visible = True
        self.ws = web.WebSocketResponse(
            heartbeat=20, max_msg_size=attachments.LIMIT + 1, compress=True
        )
        self.writable = self.ready = False
        self.changed = asyncio.Event()
        self.images = hc_images.Clipboard(self)

    @property
    def active(self):
        return self.writable and self.visible and not self.ws.closed

    @property
    def owner(self):
        if self.hub.owner is self:
            return "self"
        return "free" if self.hub.owner is None else "other"

    async def ownership(self):
        while True:
            await self.changed.wait()
            self.changed.clear()
            if self.ready:
                await self.ws.send_json({"type": "owner", "value": self.owner})

    async def output(self, stream):
        sized = False
        tail = None
        async for kind, payload in stream:
            if kind == "resize":
                cols, rows = payload
                self.hub.observed_size(payload)
                await self.ws.send_json({"type": "resize", "cols": cols, "rows": rows})
                sized = True
            elif kind == "close":
                if payload.get("reason") in ("exited", "killed"):
                    await self.ws.send_json(
                        {"type": "exit", "code": payload.get("exit_code")}
                    )
                return
            elif not sized:
                raise ConnectionError("missing hc initial grid")
            elif self.ready:
                await self.ws.send_bytes(b"D" + payload)
            else:
                # Large histories span many frames. Stream them immediately
                # but don't unlock input or fit until modes are restored.
                await self.ws.send_bytes((b"V" if tail is None else b"D") + payload)
                chunk = (tail or b"") + payload
                if not PAINT_END.search(chunk):
                    tail = chunk[-7:]
                    continue
                stream.batch_data = True
                self.ready = True
                # Explicit first opens can grant input with the completed
                # paint. No writer attachment or grid change until input/fit.
                self.writable = self.initial_write
                await self.ws.send_json(
                    {
                        "type": "ready",
                        "host_instance": self.hub.host_instance,
                        "writable": self.writable,
                        **({"local_input": True} if self.local_input else {}),
                        "resizable": False,
                        "owner": self.owner,
                    }
                )

    async def inputs(self):
        async for frame in self.ws:
            if not self.ready:
                raise PermissionError()
            if frame.type == web.WSMsgType.BINARY:
                if self.visible:
                    await self.images.stage(frame.data)
                continue
            if frame.type != web.WSMsgType.TEXT:
                return
            msg = json.loads(frame.data)
            if not isinstance(msg, dict):
                raise TypeError("message")
            action = msg.get("type")
            if action == "ping":
                if type(msg.get("seq")) is int and 0 <= msg["seq"] < 2**31:
                    await self.ws.send_json({"type": "pong", "seq": msg["seq"]})
            elif action == "visibility" and self.local_input:
                if type(msg.get("visible")) is not bool:
                    raise ValueError("visibility")
                # Parking does not revoke the grant or require an ack. It
                # retires this renderer from sizing and terminal replies.
                self.visible = msg["visible"]
                if not self.visible:
                    self.hub.release(self)
                    self.images.cancel()
            elif action == "access" and not self.local_input:
                if msg.get("target") != self.hub.terminal_id or msg.get("epoch") != 0:
                    raise PermissionError()
                self.images.cancel()
                enabled = msg.get("enabled") is True
                reason = None
                if enabled and "resume" in msg:
                    reason = self.hub.resume_blocker(self, msg["resume"])
                self.writable = enabled and reason is None
                if not self.writable:
                    self.hub.release(self)
                reply = {"type": "access", "writable": self.writable}
                if reason:
                    reply["reason"] = reason
                await self.ws.send_json(reply)
            elif (
                not self.visible
                or action == "ports"
                or (action == "automatic" and not self.writable)
            ):
                continue
            elif not self.writable:
                raise PermissionError()
            elif action == "release":
                self.hub.release(self)
            elif action in ("fit", "take"):
                await self.hub.resize(self, msg)
            elif action in ("input", "automatic"):
                data = msg.get("data")
                if not isinstance(data, str) or len(data) > 16384:
                    raise ValueError("input")
                if data:
                    await self.hub.write(self, data.encode(), action == "automatic")
            elif action == "paste":
                await self.images.paste()
            elif action == "cancelPaste":
                self.images.cancel()
            elif action != "theme":
                raise ValueError("action")

    async def run(self, stream):
        tasks = [
            asyncio.create_task(self.inputs()),
            asyncio.create_task(self.output(stream)),
            asyncio.create_task(self.ownership()),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            self.writable = False
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.images.close()
