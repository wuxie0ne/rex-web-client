"""Fingerprint the initial styles and classic scripts without a client rebuild."""

import asyncio
import gzip
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from aiohttp import web

from ade.responses import accepts_gzip

STATIC = Path("static")
CONTENT_TYPES = {
    ".svg": "image/svg+xml",
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".wasm": "application/wasm",
    ".woff2": "font/woff2",
}
# Only rewrite these literal URLs in our own source files. The adapter
# imports the runtime, so a runtime edit must invalidate both parent hashes.
DEPENDENCIES = {
    "xterm-engine.js": ("paint.js",),
    "engines.js": ("ghostty-engine.js", "ghostty.wasm"),
    "ghostty-engine.js": ("ghostty-web.js",),
    "style.css": ("mono.woff2", "bold.woff2", "symbols.woff2", "nerd.woff2"),
}
REFERENCE = re.compile(rb'(?:src|href)="/([a-z0-9.-]+\.(?:js|css|woff2|svg))"')


@lru_cache(maxsize=128)
def read(path, mtime_ns, ctime_ns, size):
    data = path.read_bytes()
    return data, hashlib.sha256(data).hexdigest()[:24]


def asset_path(name):
    if name in ("mono.woff2", "bold.woff2"):
        weight = "400" if name == "mono.woff2" else "700"
        root = Path("node_modules/@fontsource/jetbrains-mono/files")
        return root / f"jetbrains-mono-latin-{weight}-normal.woff2"
    return STATIC / name


def revision(name):
    path = asset_path(name)
    info = path.stat()
    data, version = read(path, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
    if name in DEPENDENCIES:
        for child in DEPENDENCIES[name]:
            ref = b"/" + child.encode()
            if ref in data:
                try:
                    _, digest = revision(child)
                except FileNotFoundError:
                    # Lazy engine failures must not take down sign-in or files.
                    continue
                data = data.replace(ref, ref + b"?v=" + digest.encode())
        version = hashlib.sha256(data).hexdigest()[:24]
    return data, version


# Mark only contiguous, plain classic scripts or styles in the entry document.
# Unmarked tags still work independently. Never accept a file list from a URL.
GROUP = re.compile(rb"<!-- bundle -->(.*?)<!-- /bundle -->", re.DOTALL)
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
    return combine(tuple((name, revision(name)[0]) for name in names))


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
        try:
            _, version = revision(match[1].decode())
        except FileNotFoundError:
            return match[0]
        return match[0][:-1] + b"?v=" + version.encode() + b'"'

    page = GROUP.sub(collect, (STATIC / "index.html").read_bytes())
    data = REFERENCE.sub(tag, page)
    return data, hashlib.sha256(data).hexdigest()[:24]


@lru_cache(maxsize=12)
def compressed(data):
    """Only public, fingerprinted build output is shared between logins."""
    return gzip.compress(data, compresslevel=6, mtime=0)


async def initial_asset(request, name):
    expected = None
    if name == "index.html":
        data, version = await asyncio.to_thread(index)
    elif "bundle" in request.query:
        expected = request.query["bundle"]
        data, version = await asyncio.to_thread(lookup_bundle, name)
    elif (
        "v" in request.query
        and Path(name).suffix in CONTENT_TYPES
        and "Range" not in request.headers
    ):
        expected = request.query["v"]
        try:
            data, version = await asyncio.to_thread(revision, name)
        except FileNotFoundError:
            raise web.HTTPNotFound() from None
    else:
        return web.FileResponse(asset_path(name))

    if any(t.value in ("*", version) for t in request.if_none_match or ()):
        response = web.Response(status=304)
    else:
        suffix = Path(name).suffix
        encoded = (
            request.method == "GET"
            and suffix in (".html", ".js", ".css", ".wasm")
            and "Range" not in request.headers
            and accepts_gzip(request)
        )
        response = web.Response(
            body=await asyncio.to_thread(compressed, data) if encoded else data,
            headers={"Content-Encoding": "gzip"} if encoded else None,
            content_type=CONTENT_TYPES[suffix],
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
    if "Content-Encoding" not in response.headers and accepts_gzip(request):
        response.enable_compression(force=web.ContentCoding.gzip)


# The entry document owns the public script and stylesheet list. Never serve
# arbitrary files from the checkout, including unreferenced development files.
PUBLIC_ASSETS = {
    "index.html",
    "editor.bundle.js",
    "xterm-engine.js",
    "ghostty.LICENSE",
    "ghostty-web.LICENSE",
    "nerd.LICENSE",
    *(
        name.decode()
        for name in REFERENCE.findall((STATIC / "index.html").read_bytes())
    ),
    *(name for children in DEPENDENCIES.values() for name in children),
}


async def assets(request):
    name = request.match_info.get("name", "index.html")
    if name in PUBLIC_ASSETS or re.fullmatch(r"editor-chunk-[A-Z0-9]{8}\.js", name):
        return await initial_asset(request, name)
    if name in (
        "xterm.mjs",
        "addon-webgl.mjs",
        "addon-search.mjs",
        "addon-fit.mjs",
    ):
        return web.FileResponse(
            Path("node_modules/@xterm") / Path(name).stem / "lib" / name
        )
    if name == "font-license.txt":
        return web.FileResponse(Path("node_modules/@fontsource/jetbrains-mono/LICENSE"))
    if name == "xterm.css":
        return web.FileResponse(Path("node_modules/@xterm/xterm/css/xterm.css"))
    raise web.HTTPNotFound()
