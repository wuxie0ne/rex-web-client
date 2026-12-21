"""Exercise an isolated rev 31 FS block with a disposable local directory."""

import asyncio
import base64
import io
import os
import secrets
import tarfile
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import WSMsgType

from rexapi import Rex

FS = "com.superlogical.fs"


@asynccontextmanager
async def fixture():
    with tempfile.TemporaryDirectory(dir="/var/tmp", prefix="rex-files-") as root:
        token = secrets.token_hex(32).encode()
        (Path(root) / "nonce").write_bytes(token)
        yield root, token


async def transfer(r, ref, args, upload=None):
    op = "download" if upload is None else "upload"
    meta = await r.call(
        FS + "." + op + "_begin",
        **ref,
        args={**args, "ref": op + ":" + str(uuid.uuid4())},
    )
    if op == "download" and (meta["entries"] != 1 or meta["size"] > 65536):
        raise ValueError("unexpected archive")
    async with await r.connect("data", "rex.data.bytes.v1") as ws:
        await ws.send_bytes(b"\x01" + base64.urlsafe_b64decode(meta["ticket"] + "=="))
        welcome = await ws.receive_bytes()
        if len(welcome) != 32 or welcome[0] != 129:
            raise ValueError("invalid bytes handshake")
        if upload is not None:
            await ws.send_bytes(upload)
            await ws.send_bytes(b"")
        data = bytearray()
        while True:
            msg = await ws.receive()
            if msg.type == WSMsgType.CLOSE:
                if msg.data != 1000:
                    raise RuntimeError(f"{op} failed with close {msg.data}")
                return data
            if msg.type != WSMsgType.BINARY or len(data) + len(msg.data) > 131072:
                raise ValueError("unexpected transfer frame")
            data.extend(msg.data)


async def verify(r, ref, path, expected):
    raw = await transfer(r, ref, {"paths": [path]})
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
        entries = tar.getmembers()
        if (
            len(entries) != 1
            or not entries[0].isfile()
            or entries[0].size != len(expected)
        ):
            raise ValueError("expected one regular file")
        if tar.extractfile(entries[0]).read() != expected:
            raise ValueError("byte mismatch")


async def main():
    path = os.environ["REX_TEST_SOCKET"]
    async with (
        asyncio.timeout(30),
        fixture() as (root, token),
        Rex(path) as r,
    ):
        created = await r.call(
            "session.create",
            label="fs-" + secrets.token_hex(6),
            initial_windows=[{"layout": {"block": {"flavor": FS + ".fs"}}}],
        )
        sid = created["session_id"]
        try:
            await r.call("session.attach", session_id=sid)
            ref = {
                "session_id": sid,
                "block_id": created["initial_windows"][0]["block_ids"][0],
            }
            await verify(r, ref, root + "/nonce", token)
            print("Native FS ticket, download and fixture identity OK")
            payload = secrets.token_bytes(4097)
            buf = io.BytesIO()
            entry = tarfile.TarInfo("payload.bin")
            entry.size = len(payload)
            entry.mode = 0o600
            with tarfile.open(fileobj=buf, mode="w") as tar:
                tar.addfile(entry, io.BytesIO(payload))
            await transfer(
                r,
                ref,
                {"path": root + "/", "entries": 1, "roots": 1, "size": len(payload)},
                buf.getvalue(),
            )
            await verify(r, ref, root + "/payload.bin", payload)
            print("Native FS upload and 4097-byte random binary round trip OK")
        finally:
            await r.call("session.destroy", session_id=sid)


if __name__ == "__main__":
    asyncio.run(main())
