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
                if name == "index.html":
                    self.assertIn(b"?bundle=", data)
                else:
                    self.assertEqual(data, (Path("static") / name).read_bytes())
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

    async def test_only_current_bundles_are_immutable_and_keep_source_order(self):
        page = await self.get("/", "identity")
        html = await page.text()
        groups = re.findall(r'"/([a-z0-9.-]+\?bundle=[0-9a-f]+)"', html)
        self.assertEqual(len(groups), 6)
        sources = []
        for group in groups:
            url = "/" + group
            asset = await self.get(url)
            self.assertIn("immutable", asset.headers["Cache-Control"])
            data = gzip.decompress(await asset.read())
            names = re.findall(rb"^/\* ([a-z0-9.-]+\.(?:js|css)) \*/$", data, re.M)
            sources.extend(names)
            for name in names:
                self.assertIn((Path("static") / name.decode()).read_bytes(), data)
            stale = await self.get(url + "0")
            self.assertEqual(stale.headers["Cache-Control"], "no-cache")
            self.assertEqual(gzip.decompress(await stale.read()), data)
        original = Path("static/index.html").read_bytes()
        self.assertEqual(
            sources, re.findall(rb'"/([a-z0-9.-]+\.(?:js|css))"', original)
        )
        self.assertEqual((await self.get("/app.js?bundle=any")).status, 404)
        self.assertEqual((await self.get("/config.json?v=any")).status, 404)

    async def test_edit_inside_group_invalidates_its_entry_only(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("browser_assets.STATIC", root))
        (root / "index.html").write_text(
            '<!-- bundle -->\n<script src="/app.js"></script>\n'
            '<script src="/tabs.js"></script>\n<!-- /bundle -->\n'
            '<script src="/history.js"></script>'
        )
        (root / "app.js").write_text("first() // comment")
        (root / "tabs.js").write_text("(second)()")
        (root / "history.js").write_text("same")
        page = await self.get("/", "identity")
        url, other = re.findall(r'src="([^"]+)"', await page.text())
        body = await (await self.get(url, "identity")).text()
        self.assertIn("first() // comment\n;\n", body)
        self.assertTrue(body.endswith("(second)()"))
        (root / "tabs.js").write_text("changed()")
        updated = await self.get("/", "identity")
        new, unchanged = re.findall(r'src="([^"]+)"', await updated.text())
        self.assertNotEqual(url, new)
        self.assertEqual(other, unchanged)
        stale = await self.get(url, "identity")
        self.assertEqual(stale.headers["Cache-Control"], "no-cache")
        self.assertTrue((await stale.text()).endswith("changed()"))
        self.assertIn("immutable", (await self.get(new)).headers["Cache-Control"])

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
