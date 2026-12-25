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


# Mark only contiguous, plain classic scripts or styles in the entry document.
# Unmarked tags still work independently. Never accept a file list from a URL.
GROUP = re.compile(rb"<!-- bundle -->(.*?)<!-- /bundle -->", re.S)
SCRIPT = re.compile(rb'<script src="/([a-z0-9.-]+\.js)"></script>')
STYLE = re.compile(rb'<link rel="stylesheet" href="/([a-z0-9.-]+\.css)" />')


def members(group):
    lines = group[1].strip().splitlines()
    if not lines:
        return ()
    tag = SCRIPT if lines[0].startswith(b"<script") else STYLE
    names = []
    for line in lines:
        match = tag.fullmatch(line.strip())
        if not match:
            return ()
        names.append(match[1].decode())
    return tuple(names)


@lru_cache(maxsize=16)
def combine(files):
    # Terminate trailing line comments and guard against joining JS expressions.
    separator = b"\n;\n" if files[0][0].endswith(".js") else b"\n"
    data = separator.join(
        b"/* " + name.encode() + b" */\n" + body for name, body in files
    )
    return data, hashlib.sha256(data).hexdigest()[:24]


def bundle(names):
    return combine(tuple((name, revision(STATIC / name)[0]) for name in names))


def lookup_bundle(name):
    for group in GROUP.finditer((STATIC / "index.html").read_bytes()):
        names = members(group)
        if names and names[0] == name:
            return bundle(names)
    raise web.HTTPNotFound()


def index():
    def collect(group):
        names = members(group)
        if not names:
            return group[1]
        _, version = bundle(names)
        first = group[1].strip().splitlines()[0]
        return first.replace(
            names[0].encode(), names[0].encode() + b"?bundle=" + version.encode()
        )

    def tag(match):
        _, version = revision(STATIC / match[1].decode())
        return match[0][:-1] + b"?v=" + version.encode() + b'"'

    page = GROUP.sub(collect, (STATIC / "index.html").read_bytes())
    data = REFERENCE.sub(tag, page)
    return data, hashlib.sha256(data).hexdigest()[:24]


async def initial_asset(request, name):
    expected = None
    if name == "index.html":
        data, version = await asyncio.to_thread(index)
    elif "bundle" in request.query:
        expected = request.query["bundle"]
        data, version = await asyncio.to_thread(lookup_bundle, name)
    elif name.endswith((".js", ".css")) and "v" in request.query:
        expected = request.query["v"]
        try:
            data, version = await asyncio.to_thread(revision, STATIC / name)
        except FileNotFoundError:
            raise web.HTTPNotFound() from None
    else:
        return web.FileResponse(STATIC / name)

    if any(t.value in ("*", version) for t in request.if_none_match or ()):
        response = web.Response(status=304)
    else:
        response = web.Response(
            body=data,
            content_type=CONTENT_TYPES[Path(name).suffix],
            zlib_executor_size=8192,
        )
    response.etag = version
    if expected == version:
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
