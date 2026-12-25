"""herdr-core generation 1 client, bound to one explicit Unix socket.

The wire contract is in herdrdev/herdr-core, schema/README.md. The pinned
core is v0.1.23. Newer cores may offer ordered size control and reflowable paints.
Use a fresh client after transport failure. A dropped reply does not tell us
whether the core executed a request, so the adapter never replays a write.
"""

import asyncio
import json
import re
import struct

_FRAME = struct.Struct("<IBI")
_SIZE = struct.Struct("<HH")
_SIZE_NOTICE = struct.Struct("<HHB")
_MAX_PAYLOAD = 16 << 20
_DATA, _CREDIT, _CLOSE, _RESIZE, _FOCUS, _FACTS, _AUTOMATIC, _SIZE_CONTROL = range(8)
# Each generation 1 paint ends its screen state with the win32 input mode.
# This marker can straddle two DATA frames.
PAINT_END = re.compile(rb"\x1b\[\?9001[hl]")


class HcError(RuntimeError):
    """Keep the stable RPC error kind, never the terminal or command text."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def _request(number, method, params):
    return json.dumps(
        {"jsonrpc": "2.0", "id": number, "method": method, "params": params},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()


def _message(data):
    try:
        msg = json.loads(data)
    except (ValueError, RecursionError):
        raise ConnectionError("invalid hc message") from None
    if not isinstance(msg, dict):
        raise ConnectionError("expected hc object")
    return msg


def _result(reply):
    if "error" in reply:
        data = reply["error"].get("data") or {}
        raise HcError(data.get("kind", "internal"))
    if not isinstance(reply.get("result"), dict):
        raise ConnectionError("invalid hc result")
    return reply["result"]


class HcClient:
    def __init__(self, path):
        self.path = path
        self._pending = {}
        self._channels = {}
        self._number = 0

    async def __aenter__(self):
        async with asyncio.timeout(8):
            self._reader, self._writer = await asyncio.open_unix_connection(self.path)
            try:
                params = {"generation": 1, "framed": True}
                self._writer.write(_request(0, "hello", params) + b"\n")
                await self._writer.drain()
                self.hello = _result(_message(await self._reader.readline()))
                if self.hello.get("generation") != 1 or not self.hello.get("framed"):
                    raise HcError("incompatible")
                self.features = set(self.hello.get("features", []))
                self._pump = asyncio.create_task(self._read())
                return self
            except BaseException:
                self._writer.close()
                raise

    async def __aexit__(self, *_):
        self._writer.close()
        # close() waits to flush pending bytes. A paused or wedged core
        # must not pin a hub after its last browser has disconnected.
        try:
            async with asyncio.timeout(1):
                await self._pump
        except TimeoutError:
            self._writer.transport.abort()
        except asyncio.CancelledError:
            self._writer.transport.abort()
            raise

    async def _send(self, channel, kind, data=b""):
        if self._writer.is_closing():
            raise ConnectionError("hc connection lost")
        if len(data) > _MAX_PAYLOAD:
            raise ValueError("hc frame too large")
        self._writer.write(_FRAME.pack(channel, kind, len(data)) + data)
        await self._writer.drain()

    async def _reply(self, reply):
        future = self._pending.get(reply.get("id"))
        result = reply.get("result")
        channel = result.get("channel") if isinstance(result, dict) else None
        if future is None or future.done():
            if channel:
                # A cancelled attach can still have created a viewer.
                await self._send(channel, _CLOSE)
            return
        # Both a first paint and an exit can arrive in the same read as
        # the reply. Keep the queue alive until its caller picks it up.
        queue = self._queue(channel) if channel else None
        future.set_result((reply, queue))

    def _queue(self, channel):
        if channel not in self._channels:
            self._channels[channel] = asyncio.Queue()
        return self._channels[channel]

    async def _read(self):
        try:
            while True:
                header = await self._reader.readexactly(_FRAME.size)
                channel, kind, size = _FRAME.unpack(header)
                if size > _MAX_PAYLOAD:
                    raise ConnectionError("hc frame too large")
                data = await self._reader.readexactly(size)
                if not channel:
                    await self._reply(_message(data))
                elif kind == _CLOSE:
                    queue = self._channels.pop(channel, None)
                    if queue is not None:
                        queue.put_nowait((kind, data))
                elif kind in (_DATA, _RESIZE, _SIZE_CONTROL):
                    # A subscription may start before its RPC completes.
                    # The 256 KiB credit window applies only to DATA.
                    self._queue(channel).put_nowait((kind, data))
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            self._writer.close()
            for future in self._pending.values():
                if not future.done():
                    future.set_result(None)
            for queue in self._channels.values():
                queue.put_nowait(None)
            self._channels.clear()

    async def _rpc(self, method, **params):
        self._number += 1
        number = self._number
        future = self._pending[number] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(10):
                await self._send(0, _DATA, _request(number, method, params))
                response = await future
                if response is None:
                    raise ConnectionError("hc connection lost")
                reply, queue = response
                return _result(reply), queue
        except (asyncio.CancelledError, TimeoutError):
            if future.done() and not future.cancelled() and future.result():
                reply, queue = future.result()
                if queue is not None and not self._writer.is_closing():
                    await self._send(reply["result"]["channel"], _CLOSE)
            raise
        finally:
            self._pending.pop(number, None)

    async def call(self, method, **params):
        result, _ = await self._rpc(method, **params)
        return result

    async def attach(
        self,
        terminal,
        cols,
        rows,
        *,
        observe=False,
        history=0,
        resumed=False,
        reflow=False,
    ):
        # Offer both observer protocols. A relay can downgrade the connection
        # to legacy RESIZE. Keep the separate input channel's semantics intact.
        ordered = reflow and observe and "size_control" in self.features
        info, queue = await self._rpc(
            "terminal.attach",
            terminal=terminal,
            cols=cols,
            rows=rows,
            observe=observe,
            resize_notifications=observe and "resize_notifications" in self.features,
            history=history,
            resumed=resumed,
            **({"size_control": True} if ordered else {}),
        )
        return HcStream(self, info, queue, observe, ordered)

    async def subscribe(self, **params):
        info, queue = await self._rpc("events.subscribe", **params)
        return HcEvents(self, info, queue)


class HcStream:
    def __init__(self, client, info, queue, observe, ordered=False):
        if queue is None:
            raise ConnectionError("missing hc channel")
        self._client = client
        self.info = info
        self._id = info["channel"]
        self._queue = queue
        self._observe = observe
        self.size_control = ordered and info.get("size_control") is True
        self.automatic_input = (
            "automatic_input" in client.features and info.get("automatic_input") is True
        )
        self._closed = False
        self._credit = 0
        self.batch_data = False
        self._lookahead = []

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._closed:
            raise StopAsyncIteration
        # Grant credit only as the consumer drains the stream. Slow viewers
        # cannot fill the Python process or stall an unrelated terminal.
        if self._credit and self._id in self._client._channels:
            n, self._credit = self._credit, 0
            await self._client._send(self._id, _CREDIT, struct.pack("<I", n))
        while True:
            item = self._lookahead.pop() if self._lookahead else await self._queue.get()
            if item is None:
                self._closed = True
                raise ConnectionError("hc connection lost")
            kind, data = item
            if kind == _DATA:
                if self.batch_data and not self._queue.empty():
                    data = self._batch(data)
                self._credit = len(data)
                return "data", data
            if kind == _CLOSE:
                self._closed = True
                return "close", _message(data) if data else {}
            if kind == _SIZE_CONTROL and self.size_control:
                if len(data) != _SIZE_NOTICE.size:
                    raise ConnectionError("invalid hc size notice")
                # The final byte identifies the core's grid leader. It can
                # never grant input access to a Web observer.
                cols, rows, _ = _SIZE_NOTICE.unpack(data)
                return "resize", (cols, rows)
            if kind == _RESIZE and not self.size_control:
                if len(data) != _SIZE.size:
                    raise ConnectionError("invalid hc resize")
                return "resize", _SIZE.unpack(data)

    def _batch(self, first):
        # Drain only what arrived together. Never put an interactive echo on
        # a timer, or move a resize, close or transport failure ahead of DATA.
        parts = [first]
        size = len(first)
        while size < 65536 and not self._queue.empty():
            item = self._queue.get_nowait()
            if item is None or item[0] != _DATA or size + len(item[1]) > 65536:
                self._lookahead.append(item)
                break
            parts.append(item[1])
            size += len(item[1])
        return b"".join(parts)

    async def _write(self, kind, data):
        if self._observe:
            raise PermissionError("hc observer is read-only")
        if self._closed or self._id not in self._client._channels:
            raise ConnectionError("hc channel closed")
        await self._client._send(self._id, kind, data)

    async def write(self, data, automatic=False):
        kind = _AUTOMATIC if automatic and self.automatic_input else _DATA
        await self._write(kind, data)

    async def resize(self, cols, rows):
        await self._write(_RESIZE, _SIZE.pack(cols, rows))

    async def focus(self, active):
        await self._write(_FOCUS, bytes((int(active),)))

    async def facts(self, display):
        await self._write(_FACTS, json.dumps(display).encode())

    async def close(self):
        if not self._closed:
            self._closed = True
            if self._id in self._client._channels:
                await self._client._send(self._id, _CLOSE)


class HcEvents(HcStream):
    def __init__(self, client, info, queue):
        super().__init__(client, info, queue, True)
        self._pending = bytearray()

    async def __anext__(self):
        # Event messages are lines. An hc frame may split a UTF-8 character
        # or carry multiple events. The first snapshot is in self.info.
        if self._closed:
            raise StopAsyncIteration
        while (end := self._pending.find(b"\n")) == -1:
            kind, data = await super().__anext__()
            if kind == "close":
                raise StopAsyncIteration
            self._pending.extend(data)
            if len(self._pending) > _MAX_PAYLOAD:
                raise ConnectionError("hc event too large")
        message = _message(self._pending[:end])
        del self._pending[: end + 1]
        return message
