import asyncio
import base64
import json
import re
import secrets
import struct
from dataclasses import dataclass

import aiohttp

TERM = "com.superlogical.terminal"
PROTO = "rex.data.terminal.v1"


class RevisionError(ValueError):
    pass


@dataclass(frozen=True)
class HttpsEndpoint:
    """Concrete HTTPS origin. The machine registry enforces server authorization."""

    origin: str

    def __post_init__(self):
        match = re.fullmatch(
            r"https://([a-z0-9.-]{1,253})(?::([1-9][0-9]{0,4}))?", self.origin
        )
        if not match:
            raise ValueError("expected a lowercase HTTPS origin without a path")
        domain, port = match.groups()
        labels = domain.split(".")
        if (
            len(labels) < 2
            or not labels[-1].isalpha()
            or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                for part in labels
            )
            or (port and int(port) > 65535)
        ):
            raise ValueError("invalid HTTPS host or port")


async def reject_redirect(session, context, params):
    raise ConnectionError("Rex redirects are not allowed")


class Rex:
    def __init__(self, path, *, reconnect_token=None):
        self.path = path
        self.reconnect_token = reconnect_token
        self.resumed = False
        self.ticket = None
        self.resume = None
        self.num = 0
        self.probe = None
        self.lock = asyncio.Lock()
        self.pending = {}
        self.on_event = None
        self.queries = asyncio.Semaphore(8)

    async def __aenter__(self):
        trace = aiohttp.TraceConfig()
        trace.on_request_redirect.append(reject_redirect)
        if isinstance(self.path, HttpsEndpoint):
            self.origin = self.path.origin
            connector = aiohttp.TCPConnector()
        else:
            self.origin = "http://localhost"
            connector = aiohttp.UnixConnector(path=self.path)
        self.http = aiohttp.ClientSession(
            connector=connector,
            cookie_jar=aiohttp.DummyCookieJar(),
            trace_configs=[trace],
        )
        try:
            async with asyncio.timeout(8):
                self.ws = await self.connect("control", "rex.control.v1")
                hello = {"type": "hello", "api_revision": 31, "api_min_revision": 31}
                if self.reconnect_token:
                    hello["reconnect_token"] = self.reconnect_token
                await self.ws.send_json(hello)
                first = await self.control_frame()
                if first.type == aiohttp.WSMsgType.CLOSE and first.data == 1008:
                    raise RevisionError("need API 31")
                if first.type != aiohttp.WSMsgType.TEXT:
                    raise ConnectionError("no welcome")
                welcome = json.loads(first.data)
                if (
                    welcome.get("type") != "welcome"
                    or welcome.get("protocol") != "rex.control.v1"
                    or welcome.get("api_revision") != 31
                ):
                    raise RevisionError("revision")
                client = welcome.get("client") or {}
                self.resumed = client.get("resumed") is True
                self.reconnect_token = client.get("reconnect_token")
            self.reader = asyncio.create_task(self.read())
            return self
        except BaseException:
            await self.__aexit__()
            raise

    async def __aexit__(self, *args):
        try:
            if hasattr(self, "reader"):
                self.reader.cancel()
                await asyncio.gather(self.reader, return_exceptions=True)
            if hasattr(self, "data"):
                await self.data.close()
            if hasattr(self, "ws"):
                await self.ws.close()
        finally:
            await self.http.close()

    async def ping(self):
        # A control frame is independent of the serialized Rex RPC lock.
        token = secrets.token_bytes(12)
        pong = asyncio.Event()
        self.probe = token, pong
        try:
            async with asyncio.timeout(5):
                await self.ws.ping(token)
                await pong.wait()
        finally:
            self.probe = None

    async def control_frame(self):
        while True:
            frame = await self.ws.receive()
            if frame.type == aiohttp.WSMsgType.PING:
                await self.ws.pong(frame.data)
            elif frame.type == aiohttp.WSMsgType.PONG:
                if self.probe and frame.data == self.probe[0]:
                    self.probe[1].set()
            else:
                return frame

    async def read(self):
        while True:
            frame = await self.control_frame()
            if frame.type != aiohttp.WSMsgType.TEXT:
                raise ConnectionError("control closed")
            msg = json.loads(frame.data)
            if msg.get("type") == "event" and self.on_event:
                self.on_event(msg["payload"])
            elif msg.get("type") == "response":
                future = self.pending.get(msg["id"])
                if future is not None and not future.done():
                    future.set_result(msg)

    async def connect(self, name, protocol):
        sock = await self.http.ws_connect(
            self.origin + "/api/" + name,
            protocols=[protocol],
            max_msg_size=16 << 20,
            autoping=name != "control",
        )

        if sock.protocol != protocol:
            await sock.close()
            raise ValueError("subprotocol mismatch")
        return sock

    async def call(self, method, **payload):
        # Only independent reads may overlap. Serialize mutations through their replies.
        independent = method in {
            "block_creator.list",
            "session.view",
            TERM + ".process",
            TERM + ".program_status",
            TERM + ".ports",
            TERM + ".program_resume_records",
            TERM + ".blob_read",
            TERM + ".title",
        }
        async with self.queries if independent else self.lock, asyncio.timeout(10):
            self.num += 1
            rid = str(self.num)
            future = self.pending[rid] = asyncio.get_running_loop().create_future()
            try:
                await self.ws.send_json(
                    {"type": "request", "id": rid, "method": method, "payload": payload}
                )
                await asyncio.wait(
                    [future, self.reader], return_when=asyncio.FIRST_COMPLETED
                )
                if not future.done():
                    raise ConnectionError("control lost")
                msg = future.result()
            finally:
                self.pending.pop(rid)
            if "error" in msg:
                raise RuntimeError(msg["error"]["code"])
            return msg.get("payload", {})

    async def stream(self, ref, offset=None):
        async with asyncio.timeout(10):
            if offset is None:
                ticket, self.ticket = self.ticket, None
                if not ticket:
                    reply = await self.call(
                        "data.connect", **ref, data_ref_id="terminal", subprotocol=PROTO
                    )
                    ticket = reply["ticket"]
                request = b"\x01" + base64.urlsafe_b64decode(ticket + "==")
            else:
                request = b"\x02" + self.resume + struct.pack("<Q", offset)
            data = self.data = await self.connect("data", PROTO)
            await data.send_bytes(request)
            hello = await data.receive_bytes()
            if len(hello) != 32 or hello[0] != 129:
                raise ValueError("data handshake")
            nonce = struct.unpack_from("<Q", hello, 24)[0]
            if not nonce:
                raise ValueError("channel nonce")
            self.resume = (
                hello[1:17] if struct.unpack_from("<I", hello, 20)[0] else None
            )
            return data, b"\x1b_rex1;%d;" % nonce


class TerminalGone(ValueError):
    """The requested terminal no longer belongs to the session."""


def blocks(view):
    # Rex omits empty arrays after the final child exits.
    for w in view.get("windows", []):
        for layer in w.get("layers", []):
            for b in layer.get("blocks", []):
                if b["creator_name"] == TERM:
                    yield w, b


async def attach(r, sid, bid=None, *, issue_ticket=False):
    joined = None
    if issue_ticket:
        try:
            bootstrap = await r.call(
                "session.bootstrap",
                event_scope="session",
                attach_session_ids=[sid],
                data_tickets=[
                    {
                        "creator_name": TERM,
                        "data_ref_id": "terminal",
                        "subprotocol": PROTO,
                    }
                ],
            )
        except RuntimeError as exc:
            if str(exc) not in ("method_not_found", "bad_request"):
                raise
        else:
            joined = next(
                (
                    item
                    for item in bootstrap.get("attached_sessions") or []
                    if item["view"]["session_id"] == sid
                ),
                None,
            )
            if not joined:
                raise TerminalGone("unknown session")
            r.client_id = bootstrap["client_id"]
            r.ticket = next(
                (
                    item["ticket"]
                    for item in bootstrap.get("data_tickets") or []
                    if item["session_id"] == sid
                    and item["block_id"] == bid
                    and item["data_ref_id"] == "terminal"
                    and item.get("subprotocol", PROTO) == PROTO
                ),
                None,
            )
    if joined is None:
        joined = await r.call("session.attach", session_id=sid)
        r.client_id = joined.get("client_id")
    view = joined["view"]
    for w, b in blocks(view):
        if bid is None or bid == b["block_id"]:
            return {"session_id": view["session_id"], "block_id": b["block_id"]}
    raise TerminalGone("unknown terminal")


class Frames:
    """Recognize only the negotiated APC marker, across arbitrary WS boundaries."""

    def __init__(self, prefix):
        self.prefix = prefix
        self.buf = bytearray()
        self.initial = True
        self.start = 0

    def feed(self, chunk):
        self.buf.extend(chunk)
        while self.buf:
            i = self.buf.find(self.prefix, self.start)
            if i < 0:
                if len(self.buf) > 32 << 20:
                    raise ValueError("snapshot limit")
                if self.initial:
                    self.start = max(0, len(self.buf) - len(self.prefix) + 1)
                else:
                    n = min(len(self.buf), len(self.prefix) - 1)
                    while n and self.buf[-n:] != self.prefix[:n]:
                        n -= 1
                    if len(self.buf) > n:
                        yield "output", bytes(self.buf[: len(self.buf) - n])
                        del self.buf[: len(self.buf) - n]
                return
            self.start = i
            j = self.buf.find(b"\x1b\\", i + len(self.prefix))
            if j < 0:
                if len(self.buf) - i > 1 << 20:
                    raise ValueError("APC limit")
                return
            event = json.loads(bytes(self.buf[i + len(self.prefix) : j]))
            if self.initial:
                if self.buf[:8] != b"GHOSTSNP" or event["type"] != "resize":
                    raise ValueError("unknown snapshot")
                yield "resize", event
                yield "snapshot", bytes(self.buf[:i])
                self.initial = False
            else:
                if i:
                    yield "output", bytes(self.buf[:i])
                yield event["type"], event
            del self.buf[: j + 2]
            self.start = 0


async def frames(r, ref):
    data, prefix = await r.stream(ref)
    parser = Frames(prefix)
    offset = 0
    recovered = False
    try:
        while True:
            msg = await data.receive()
            if msg.type != aiohttp.WSMsgType.BINARY:
                # Only resume an interrupted upstream data leg. The parser,
                # browser and control connection must all still be alive.
                if msg.type not in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.ERROR,
                ):
                    raise ValueError("unexpected terminal frame")
                code = data.close_code
                if (
                    parser.initial
                    or r.reader.done()
                    or not r.resume
                    or recovered
                    or code not in (None, 1001, 1006)
                ):
                    raise ConnectionError("data closed")
                yield "interrupted", {}
                await data.close()
                data, new_prefix = await r.stream(ref, offset)
                if new_prefix != prefix:
                    raise ValueError("stream changed")
                recovered = True
                yield "resumed", {}
                continue
            for item in parser.feed(msg.data):
                yield item
            # Bytes kept in the parser (even a partial APC marker) count
            # exactly once. Never include bytes prefetched by the WebSocket.
            offset += len(msg.data)
            recovered = False
    finally:
        await data.close()
