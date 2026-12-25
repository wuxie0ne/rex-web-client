"""Static transfers must never change the cache policy for user content."""

import gzip
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
                data = gzip.decompress(await response.read())
                plain = (
                    re.sub(rb"\?v=[a-f0-9]{24}", b"", data)
                    if name == "index.html"
                    else data
                )
                self.assertEqual(plain, (Path("static") / name).read_bytes())
                cached = await self.get(
                    path, **{"If-None-Match": response.headers["ETag"]}
                )
                self.assertEqual(cached.status, 304)
                self.assertEqual(await cached.read(), b"")
                changed = await self.get(path, **{"If-None-Match": '"old"'})
                self.assertEqual(changed.status, 200)
                body = await changed.read()
                if changed.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                self.assertEqual(body, data)

    async def test_only_current_fingerprints_are_immutable(self):
        page = await self.get("/", "identity")
        html = await page.text()
        for name in ("app.js", "style.css"):
            url = re.search(rf'"/{re.escape(name)}\?v=[0-9a-f]+"', html)[0].strip('"')
            asset = await self.get(url)
            self.assertIn("immutable", asset.headers["Cache-Control"])
            self.assertEqual(
                gzip.decompress(await asset.read()),
                (Path("static") / name).read_bytes(),
            )
            stale = await self.get(url + "0")
            self.assertEqual(stale.headers["Cache-Control"], "no-cache")
            self.assertEqual(await stale.read(), await asset.read())
        self.assertEqual((await self.get("/config.json?v=any")).status, 404)

    async def test_edit_invalidates_index_and_only_changed_script(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("browser_assets.STATIC", root))
        (root / "index.html").write_text(
            '<script src="/app.js"></script><script src="/tabs.js"></script>'
        )
        (root / "app.js").write_text("first")
        (root / "tabs.js").write_text("same")
        original = await self.get("/", "identity")
        urls = re.findall(r'src="([^"]+)"', await original.text())
        (root / "app.js").write_text("other")
        changed = await self.get(
            "/", "identity", **{"If-None-Match": original.headers["ETag"]}
        )
        self.assertEqual(changed.status, 200)
        updated = re.findall(r'src="([^"]+)"', await changed.text())
        self.assertNotEqual(urls[0], updated[0])
        self.assertEqual(urls[1], updated[1])
        stale = await self.get(urls[0], "identity")
        self.assertEqual(stale.headers["Cache-Control"], "no-cache")
        self.assertEqual(await stale.text(), "other")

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
