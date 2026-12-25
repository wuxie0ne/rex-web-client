"""Static transfers must never change the cache policy for user content."""

import gzip
import tempfile
import unittest
from pathlib import Path

from machines import Machines
from tests.web_client import signed_in_client


class Assets(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        registry = Machines({"rex_local": False}, root / "machines.json")
        self.client, self.headers = await signed_in_client(self, registry)

    async def get(self, path, encoding="gzip", **extra):
        return await self.client.get(
            path,
            headers={**self.headers, "Accept-Encoding": encoding, **extra},
            auto_decompress=False,
        )

    async def test_compress_and_revalidate_public_assets(self):
        for name in ("index.html", "app.js", "style.css", "ghostty.wasm"):
            with self.subTest(name=name):
                path = "/" if name == "index.html" else "/" + name
                response = await self.get(path)
                self.assertEqual(response.status, 200)
                self.assertIn("no-cache", response.headers["Cache-Control"])
                self.assertEqual(response.headers["Vary"], "Accept-Encoding")
                self.assertEqual(response.headers["Content-Encoding"], "gzip")
                self.assertEqual(
                    gzip.decompress(await response.read()),
                    (Path("static") / name).read_bytes(),
                )
                cached = await self.get(
                    path, **{"If-None-Match": response.headers["ETag"]}
                )
                self.assertEqual(cached.status, 304)
                self.assertEqual(await cached.read(), b"")
                changed = await self.get(path, **{"If-None-Match": '"old"'})
                self.assertEqual(changed.status, 200)
                self.assertEqual(
                    await changed.read(), (Path("static") / name).read_bytes()
                )

    async def test_plain_font_range_and_api(self):
        for encoding in ("identity", "gzip;q=0"):
            response = await self.get("/app.js", encoding)
            self.assertNotIn("Content-Encoding", response.headers)
            self.assertEqual(await response.read(), Path("static/app.js").read_bytes())
        response = await self.get("/ghostty.wasm", Range="bytes=0-3")
        self.assertEqual(response.status, 206)
        self.assertEqual(await response.read(), b"\x00asm")
        font = await self.get("/mono.woff2")
        self.assertNotIn("Content-Encoding", font.headers)
        self.assertTrue((await font.read()).startswith(b"wOF2"))
        private = await self.get("/api/machines")
        self.assertEqual(private.status, 200)
        self.assertEqual(private.headers["Cache-Control"], "no-store")
        self.assertNotIn("Content-Encoding", private.headers)
