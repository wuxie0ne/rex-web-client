"""One PNG for a supported foreground TUI, on its own host."""

import asyncio
import io
import re
import shlex
import sys

from PIL import Image

from machines import SSH
from rexapi import TERM

LIMIT = 12 << 20
STORE = """
import os, stat, sys, tempfile, time
root=f"/run/user/{os.getuid()}/rex-web-attachments"
os.umask(0o077)
os.makedirs(root, mode=0o700, exist_ok=True)
st=os.lstat(root)
assert stat.S_ISDIR(st.st_mode) and st.st_uid==os.getuid() and st.st_mode&0o077==0
for item in os.scandir(root):
    if item.name.startswith('clip-') and item.name.endswith('.png') and item.is_file(follow_symlinks=False):
        try:
            if time.time()-item.stat().st_mtime>86400:os.unlink(item.path)
        except FileNotFoundError:pass
data=sys.stdin.buffer.read()
assert len(data)==int(sys.argv[1])
with tempfile.NamedTemporaryFile(dir=root,prefix='clip-',suffix='.png',delete=False) as f:
    f.write(data)
print(f.name)
"""


def verify(data):
    if len(data) > LIMIT:
        raise ValueError
    with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
        if im.width * im.height > 32_000_000:
            raise ValueError
        im.verify()


async def recipient(r, ref):
    proc = await r.call(TERM + ".process", **ref, args={})
    fg = proc.get("foreground") or {}
    app = fg.get("name")
    if app == "node" and fg.get("argv0", "").split("/")[-1] == "pi":
        app = "pi"
    if app not in ("codex", "pi", "agy"):
        return None
    modes = await r.call(TERM + ".modes", **ref, args={})
    if any(m["name"] == "bracketed_paste" and m["set"] for m in modes["modes"]):
        return app, fg["pid"]
    return None


async def store(alias, data):
    await asyncio.to_thread(verify, data)
    if alias:
        cmd = (
            *SSH,
            "-T",
            "-oClearAllForwardings=yes",
            alias,
            "/usr/bin/python3 -IBS -c " + shlex.quote(STORE) + " " + str(len(data)),
        )
    else:
        cmd = (sys.executable, "-IBS", "-c", STORE, str(len(data)))
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(25):
            out, _ = await proc.communicate(data)
        path = out.decode().strip()
        if proc.returncode or not re.fullmatch(
            r"/run/user/[0-9]+/rex-web-attachments/clip-[\w-]+\.png",
            path,
        ):
            raise ValueError
        return path
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
