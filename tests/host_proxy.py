"""Transport fixtures for private host connections."""

import asyncio
import json
from contextlib import asynccontextmanager
from email.parser import BytesHeaderParser


class LostReply:
    """Disconnect once after an operation commits, before its reply arrives."""

    def __init__(self, path, action):
        self.request = f"POST /v1/{path} HTTP/1.1".encode()
        self.action = action
        self.calls = []
        self.dropped = False

    @asynccontextmanager
    async def between(self, socket):
        self.socket = socket
        proxy = socket.with_name("fault.sock")
        async with await asyncio.start_unix_server(self.relay, path=proxy):
            yield proxy
            assert self.dropped, "no successful reply was dropped"

    async def relay(self, client, downstream):
        upstream = None
        try:
            # HTTP/1.1 with JSON request bodies. One request per connection
            # leaves the fixture independent of either gateway's pool reuse.
            header = await client.readuntil(b"\r\n\r\n")
            request, rest = header.split(b"\r\n", 1)
            headers = BytesHeaderParser().parsebytes(rest)
            reader, upstream = await asyncio.open_unix_connection(self.socket)
            if headers.get("Upgrade", "").lower() == "websocket":
                upstream.write(header)
                await tunnel(client, downstream, reader, upstream)
                return
            body = await client.readexactly(int(headers.get("Content-Length", "0")))
            upstream.write(header[:-2] + b"Connection: close\r\n\r\n" + body)
            reply = await reader.read()
            if request == self.request:
                action = json.loads(body)["action"]
                if self.calls or action == self.action:
                    self.calls.append(action)
                if (
                    action == self.action
                    and len(self.calls) == 1
                    and reply.startswith(b"HTTP/1.1 200 ")
                ):
                    self.dropped = True
                    return
            downstream.write(reply)
            await downstream.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            downstream.close()
            if upstream:
                upstream.close()


async def tunnel(client, downstream, reader, upstream):
    async def forward(src, dst):
        while data := await src.read(65536):
            dst.write(data)
            await dst.drain()

    tasks = [
        asyncio.create_task(forward(client, upstream)),
        asyncio.create_task(forward(reader, downstream)),
    ]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
