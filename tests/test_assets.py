"""Static transfers must never change the cache policy for user content."""

import gzip
import re
import struct
import tempfile
import unittest
from pathlib import Path

from tests.ade_fixture import studio_config
from tests.web_client import signed_in_client


class Assets(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client, self.headers = await signed_in_client(
            self, root, studio_config(root / "unused.sock")
        )

    async def get(self, path, encoding="gzip", **extra):
        return await self.client.get(
            path,
            headers={**self.headers, "Accept-Encoding": encoding, **extra},
            auto_decompress=False,
        )

    async def test_embedded_page_preserves_sources_and_preloads(self):
        page = await self.get("/", "identity")
        html = await page.text()
        icon = re.search(r'<link rel="icon" [^>]*href="([^"]+)"', html)[1]
        image = await self.get(icon)
        self.assertEqual(image.content_type, "image/svg+xml")
        self.assertEqual(await image.read(), Path("static/portico.svg").read_bytes())

        manifest = await self.get(
            re.search(r'<link rel="manifest" href="([^"]+)"', html)[1]
        )
        self.assertEqual(manifest.content_type, "application/manifest+json")
        app = await manifest.json()
        self.assertEqual(app["start_url"], "/")
        self.assertEqual(app["display"], "standalone")
        self.assertEqual(
            {icon["sizes"] for icon in app["icons"]}, {"192x192", "512x512"}
        )
        for icon in app["icons"]:
            response = await self.get(icon["src"])
            self.assertEqual(response.content_type, "image/png")
            self.assertIn("immutable", response.headers["Cache-Control"])
            width, height = struct.unpack(">II", (await response.read())[16:24])
            self.assertEqual(icon["sizes"], f"{width}x{height}")

        self.assertEqual(html.count("<script"), 1)
        self.assertRegex(
            html,
            r'<script type="module" src="/app\.bundle\.js\?v=[a-f0-9]{24}"></script>',
        )
        # The gateway only combines stylesheets. It fingerprints lazy imports
        # inside the application module without changing its other bytes.
        bodies = []
        for url in re.findall(r'"/([a-z0-9.-]+\.(?:js|css)\?[^"]+)"', html):
            response = await self.get("/" + url)
            self.assertIn("immutable", response.headers["Cache-Control"])
            bodies.append(gzip.decompress(await response.read()))
        bundled = b"\n".join(bodies)
        for name in (
            b"ghostty-engine.js",
            b"xterm-engine.js",
            b"xterm.css",
            b"editor.bundle.js",
        ):
            ref = re.search(rb"/" + re.escape(name) + rb"\?v=[a-f0-9]{24}", bundled)
            self.assertIsNotNone(ref, name)
            response = await self.get(ref[0].decode(), "identity")
            self.assertIn("immutable", response.headers["Cache-Control"])
            await response.read()
        source = re.sub(rb"\?v=[0-9a-f]{24}", b"", bundled)
        offset = 0
        index = Path("static/index.html").read_bytes()
        for name in re.findall(rb'"/([a-z0-9.-]+\.(?:js|css))"', index):
            data = (Path("static") / name.decode()).read_bytes()
            start = source.find(data, offset)
            self.assertGreaterEqual(start, 0, name)
            offset = start + len(data)

        mono = re.search(r'"/(mono.woff2\?v=[0-9a-f]+)"', html)[1]
        self.assertIn(mono.encode(), bundled)
        font = await self.get("/" + mono)
        self.assertEqual(font.content_type, "font/woff2")
        self.assertNotIn("Content-Encoding", font.headers)
        self.assertTrue((await font.read()).startswith(b"wOF2"))
        wasm = re.search(rb"/(ghostty\.wasm\?v=[0-9a-f]+)", bundled)[1]
        partial = await self.get("/" + wasm.decode(), Range="bytes=0-3")
        self.assertEqual(partial.content_type, "application/wasm")
        self.assertEqual(partial.status, 206)
        self.assertEqual(await partial.read(), b"\x00asm")

    async def test_revalidate_on_one_connection(self):
        # Exercise real HTTP framing after a compressed response and a bodyless 304.
        response = await self.get("/app.bundle.js")
        self.assertEqual(response.headers["Vary"], "Accept-Encoding")
        self.assertIn("no-cache", response.headers["Cache-Control"])
        data = gzip.decompress(await response.read())
        cached = await self.get(
            "/app.bundle.js", **{"If-None-Match": response.headers["ETag"]}
        )
        self.assertEqual(cached.status, 304)
        self.assertEqual(await cached.read(), b"")
        plain = await self.get(
            "/app.bundle.js", "gzip;q=0", **{"If-None-Match": '"old"'}
        )
        self.assertEqual(plain.status, 200)
        self.assertNotIn("Content-Encoding", plain.headers)
        self.assertEqual(await plain.read(), data)

    async def test_public_asset_policy_stays_out_of_private_routes(self):
        for url in (
            "/config.json",
            "/config.json?v=any",
            "/app.js",
            "/app.bundle.js?bundle=any",
        ):
            self.assertEqual((await self.get(url)).status, 404)
        private = await self.get("/api/machines")
        self.assertEqual(private.status, 200)
        self.assertEqual(private.headers["Cache-Control"], "no-store")
        self.assertNotIn("Content-Encoding", private.headers)
