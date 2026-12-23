"""One PNG for a supported foreground TUI, on its own host."""

import asyncio
import io
import os
import secrets
import stat
import tempfile
import time
from pathlib import Path

from PIL import Image

LIMIT = 12 << 20
LOCAL_ROOT = Path(f"/run/user/{os.getuid()}/rex-web-attachments")


def verify(data):
    if len(data) > LIMIT:
        raise ValueError
    try:
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            if im.width * im.height > 32_000_000:
                raise ValueError
            im.verify()
    except (Image.DecompressionBombError, SyntaxError, OSError) as exc:
        raise ValueError("invalid PNG") from exc


def supported_app(name, argv0):
    if name == "node" and argv0.split("/")[-1] == "pi":
        return "pi"
    return name if name in ("codex", "pi", "agy") else None


async def recipient(r, ref):
    from rexapi import TERM

    proc = await r.call(TERM + ".process", **ref, args={})
    fg = proc.get("foreground") or {}
    app = supported_app(fg.get("name"), fg.get("argv0", ""))
    if not app:
        return None
    modes = await r.call(TERM + ".modes", **ref, args={})
    if any(m["name"] == "bracketed_paste" and m["set"] for m in modes["modes"]):
        return app, fg["pid"]
    return None


def store_local(data, root=None):
    root = LOCAL_ROOT if root is None else root
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise PermissionError
    cutoff = time.time() - 86400
    for item in root.glob("clip-*.png"):
        try:
            info = item.lstat()
            if stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff:
                item.unlink()
        except FileNotFoundError:
            pass
    with tempfile.NamedTemporaryFile(
        dir=root, prefix="clip-", suffix=".png", delete=False
    ) as f:
        try:
            f.write(data)
            f.flush()
        except OSError:
            Path(f.name).unlink(missing_ok=True)
            raise
        return f.name


async def store(endpoint, data, authorized):
    import native_files
    from rexapi import HttpsEndpoint

    await asyncio.to_thread(verify, data)
    if not authorized():
        raise PermissionError
    if not isinstance(endpoint, HttpsEndpoint):
        return await asyncio.to_thread(store_local, data)
    # terminal.upload_begin types paths automatically. Use the FS block instead
    # so a change of foreground process or input grant can still cancel paste.
    name = "rex-clip-" + secrets.token_hex(16) + ".png"
    path = "/var/tmp/" + name
    with io.BytesIO(data) as buf:
        result = await native_files.commit(
            endpoint, path, name, buf, len(data), authorized
        )
    if not result.get("done"):
        raise OSError("image transfer failed")
    return path
