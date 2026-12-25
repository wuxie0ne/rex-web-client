"""Fingerprint the initial styles and classic scripts without a client rebuild."""

import asyncio
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from aiohttp import web

from ade.responses import accepts_gzip

STATIC = Path("static")
CONTENT_TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
REFERENCE = re.compile(rb'(?:src|href)="/([a-z0-9.-]+\.(?:js|css))"')


@lru_cache(maxsize=128)
def read(path, mtime_ns, ctime_ns, size):
    data = path.read_bytes()
    return data, hashlib.sha256(data).hexdigest()[:24]


def revision(path):
    info = path.stat()
    return read(path, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


def index():
    def tag(match):
        _, version = revision(STATIC / match[1].decode())
        return match[0][:-1] + b"?v=" + version.encode() + b'"'

    data = REFERENCE.sub(tag, (STATIC / "index.html").read_bytes())
    return data, hashlib.sha256(data).hexdigest()[:24]


async def initial_asset(request, name):
    if name == "index.html":
        data, version = await asyncio.to_thread(index)
    elif name.endswith((".js", ".css")) and "v" in request.query:
        try:
            data, version = await asyncio.to_thread(revision, STATIC / name)
        except FileNotFoundError:
            raise web.HTTPNotFound() from None
    else:
        return web.FileResponse(STATIC / name)

    immutable = name != "index.html" and request.query.get("v") == version
    if any(t.value in ("*", version) for t in request.if_none_match or ()):
        response = web.Response(status=304)
    else:
        response = web.Response(
            body=data,
            content_type=CONTENT_TYPES[Path(name).suffix],
            zlib_executor_size=8192,
        )
    response.etag = version
    if immutable:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def prepare_asset(request, response):
    response.headers.setdefault("Cache-Control", "no-cache")
    if request.path != "/" and not request.path.endswith(
        (".html", ".js", ".mjs", ".css", ".wasm")
    ):
        return
    response.headers["Vary"] = "Accept-Encoding"
    if request.method != "GET" or "Range" in request.headers or response.status != 200:
        return
    # aiohttp 3.14 emits a gzip body after a 304. Keep conditional file
    # transfers plain until test_assets passes without this guard.
    if isinstance(response, web.FileResponse) and any(
        h.lower().startswith("if-") for h in request.headers
    ):
        return
    if accepts_gzip(request):
        response.enable_compression(force=web.ContentCoding.gzip)
