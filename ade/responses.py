"""HTTP transfer policy shared by the ADE host and the browser gateway."""

from aiohttp import HttpVersion11, web


def accepts_gzip(request):
    encodings = request.headers.get("Accept-Encoding", "").lower().split(",")
    return "gzip" in map(str.strip, encodings)


def compress_json(request, response):
    # Only completed JSON reads. File downloads keep their length for progress,
    # and streams, login responses and mutation receipts stay on their own paths.
    if (
        request.method == "GET"
        and request.version == HttpVersion11
        and isinstance(response, web.Response)
        and not response.prepared
        and response.status == 200
        and response.content_type == "application/json"
        and (response.content_length or 0) >= 1024
        and "Content-Encoding" not in response.headers
        and "Content-Length" not in response.headers
        and accepts_gzip(request)
    ):
        # Use aiohttp's streaming compressor so large diffs can yield to
        # interactive terminal traffic while the worker compresses the body.
        response.enable_chunked_encoding()
        response.enable_compression(force=web.ContentCoding.gzip)
        response.headers["Cache-Control"] = "no-store"
        response.headers.add("Vary", "Accept-Encoding")
