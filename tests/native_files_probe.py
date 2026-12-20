"""Disposable rev 31 FS block. SSH, if specified, only manages the test directory."""

import asyncio
import base64
import io
import os
import secrets
import shlex
import sys
import tarfile
import uuid
from contextlib import asynccontextmanager

from aiohttp import WSMsgType

import server
from machines import Machines
from rexapi import Rex

FS = "com.superlogical.fs"
FIXTURE = """
import tempfile,sys,pathlib
with tempfile.TemporaryDirectory(dir="/var/tmp",prefix="rex-files-") as root:
    token=sys.stdin.readline().strip()
    path=pathlib.Path(root)
    (path/"nonce").write_text(token)
    print(root,flush=True)
    sys.stdin.readline()
"""


@asynccontextmanager
async def fixture(alias):
    command = [sys.executable, "-c", FIXTURE]
    if alias:
        command = [
            "ssh",
            "-oBatchMode=yes",
            "--",
            alias,
            "python3 -c " + shlex.quote(FIXTURE),
        ]
    proc = await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
    )
    try:
        token = secrets.token_hex(32).encode()
        proc.stdin.write(token + b"\n")
        root = (await proc.stdout.readline()).decode().strip()
        if not root.startswith("/var/tmp/rex-files-"):
            raise RuntimeError("fixture did not start")
        yield root, token
    finally:
        proc.stdin.close()
        if await proc.wait():
            raise RuntimeError("check fixture cleanup")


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
    path = os.environ.get("REX_TEST_SOCKET", Machines(server.config).socket)
    async with (
        asyncio.timeout(30),
        fixture(os.getenv("REX_TEST_SSH")) as (root, token),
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
