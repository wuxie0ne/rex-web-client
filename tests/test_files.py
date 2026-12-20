import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

import files
import server
from machines import HttpsTargets, Machines
from remote_read import LIMIT


class Files(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        base = Path(home.name)
        root = base / "src"
        root.mkdir()
        self.root = root
        (base / "outside").write_text("outside")
        (root / "dir").mkdir()
        (root / "link").symlink_to(base / "outside")
        (root / "alias").symlink_to(root / "dir")
        (root / "escape").symlink_to(base)
        os.mkfifo(root / "pipe")
        source = (
            Path("remote_read.py")
            .read_text()
            .replace('HOME = os.path.expanduser("~")', "HOME = " + repr(str(root)))
        )
        self.enterContext(
            patch.object(files, "LOCAL", (sys.executable, "-IBS", "-c", source))
        )
        registry = Machines({"ssh_targets": []}, base / "state.json")
        self.enterContext(
            patch.object(server, "sessions", {"ok": time.monotonic() + 120})
        )
        self.enterContext(patch.object(server, "codes", {}))
        self.enterContext(patch("builtins.print"))
        self.client = await self.enterAsyncContext(
            TestClient(TestServer(server.make_app([], registry=registry)))
        )
        self.headers = {
            "Host": server.urlsplit(server.origin).netloc,
            "Cookie": server.cookie + "=ok",
        }

    async def get(self, action="tree", path=""):
        return await self.client.get(
            "/api/local/files/" + action, params={"path": path}, headers=self.headers
        )

    async def test_boundary(self):
        for path in (
            "../outside",
            "dir/../link",
            "dir//x",
            "x\0",
            "..\\a",
        ):
            self.assertEqual((await self.get("download", path)).status, 400, path)
        for path in ("link", "escape/outside", "alias", "pipe", "dir"):
            self.assertEqual((await self.get("download", path)).status, 403, path)
        for path in ("/proc", "/sys", "/dev"):
            self.assertEqual((await self.get("tree", path)).status, 403)
        self.assertEqual((await self.get("preview", "gone")).status, 404)
        rows = (await (await self.get()).json())["items"]
        self.assertEqual(
            {r["name"] for r in rows if r["kind"] == "blocked"},
            {"link", "alias", "escape", "pipe"},
        )
        (self.root / "dir").rename(self.root / "moved")
        (self.root / "dir").symlink_to(self.root.parent)
        self.assertEqual((await self.get("preview", "dir/outside")).status, 403)

    async def test_partial_directory_delete(self):
        folder = self.root / "dir"
        child = folder / "file"
        child.touch()
        items = (await (await self.get()).json())["items"]
        token = next(i["identity"] for i in items if i["name"] == "dir")

        async def delete(identity):
            return await self.client.post(
                "/api/local/files/delete",
                params={"path": str(folder)},
                json={"identity": identity, "confirm": str(folder), "permanent": True},
                headers={**self.headers, "Origin": server.origin},
            )

        stale = await delete("stale")
        self.assertEqual(stale.status, 412)
        self.assertEqual(stale.headers["X-Delete-State"], "unstarted")
        self.assertTrue(child.exists())
        # Fail the final rmdir after the child has already been unlinked.
        *args, source = files.LOCAL
        source = source.replace(
            "os.rmdir(name, dir_fd=parent)", "raise OSError(errno.EXDEV, 'mount')"
        )
        with patch.object(files, "LOCAL", (*args, source)):
            res = await delete(token)
        self.assertEqual(res.status, 422)
        self.assertEqual(res.headers["X-Delete-State"], "partial")
        self.assertFalse(child.exists())
        self.assertTrue(folder.exists())

    async def test_entry_changes(self):
        async def change(action, path, **body):
            return await self.client.post(
                "/api/local/files/" + action,
                params={"path": str(path)},
                json=body,
                headers={**self.headers, "Origin": server.origin},
            )

        folder = self.root / "dir"
        (folder / "keep").write_text("safe")
        target = self.root / "draft"
        target.write_text("old")
        items = {
            r["name"]: r["identity"] for r in (await (await self.get()).json())["items"]
        }
        for name in ("..", "dir/a", "/outside", "", r"a\b", "a\b"):
            self.assertEqual(
                (
                    await change("rename", target, identity=items["draft"], name=name)
                ).status,
                400,
            )
        self.assertEqual(
            (
                await change("rename", target, identity=items["draft"], name="dir")
            ).status,
            409,
        )
        self.assertEqual(
            (
                await change(
                    "rename", self.root / "link", identity=items["link"], name="dest"
                )
            ).status,
            403,
        )
        self.assertEqual(
            (await change("delete", target, identity=items["draft"])).status, 400
        )
        self.assertEqual(
            (
                await change(
                    "delete", target, identity=items["draft"], confirm=str(target)
                )
            ).status,
            400,
        )
        self.assertTrue(target.exists())
        target.write_text("external edit")
        self.assertEqual(
            (
                await change(
                    "delete",
                    target,
                    identity=items["draft"],
                    confirm=str(target),
                    permanent=True,
                )
            ).status,
            412,
        )
        self.assertEqual(target.read_text(), "external edit")
        renamed = self.root / "新目录"
        self.assertEqual(
            (
                await change("rename", folder, identity=items["dir"], name=renamed.name)
            ).status,
            200,
        )
        (renamed / "nested").mkdir()
        (renamed / "nested" / "link").symlink_to(self.root.parent)
        deleted = await change(
            "delete",
            renamed,
            identity=items["dir"],
            confirm=str(renamed),
            permanent=True,
        )
        self.assertEqual(deleted.status, 200)
        self.assertFalse(renamed.exists())
        self.assertEqual((await deleted.json())["path"], str(renamed))
        self.assertEqual(target.read_text(), "external edit")
        self.assertFalse((self.root / ".rex-web-trash").exists())
        current = next(
            r
            for r in (await (await self.get()).json())["items"]
            if r["name"] == "draft"
        )
        self.assertEqual(
            (
                await change(
                    "delete",
                    target,
                    identity=current["identity"],
                    confirm=str(target),
                    permanent=True,
                )
            ).status,
            200,
        )
        self.assertFalse(target.exists())
        self.assertFalse((self.root / ".rex-web-trash").exists())

    async def test_methods(self):
        url = "/api/local/files/tree"
        self.assertEqual(
            (await self.client.get(url, headers={"Host": self.headers["Host"]})).status,
            401,
        )
        self.assertEqual(
            (
                await self.client.get("/api/local/files/tree", headers=self.headers)
            ).status,
            200,
        )
        self.assertEqual(
            (
                await self.client.post(
                    url, headers={**self.headers, "Origin": server.origin}
                )
            ).status,
            405,
        )

    async def test_absolute_and_home(self):
        home = await (await self.get("tree", "~")).json()
        self.assertEqual(home["path"], str(self.root))
        absolute = str(self.root.parent / "outside")
        info = await (await self.get("preview", absolute)).json()
        self.assertEqual(info["text"], "outside")
        self.assertEqual(
            await (await self.get("tree", absolute)).json(),
            {"kind": "file", "path": absolute},
        )
        self.assertTrue(info["version"])
        res = await self.client.post(
            "/api/local/files/save",
            params={"path": absolute},
            json={"base": info["version"], "text": "edited"},
            headers={**self.headers, "Origin": server.origin},
        )
        self.assertEqual(res.status, 200)
        self.assertEqual(Path(absolute).read_text(), "edited")
        self.assertEqual((await self.get("tree", "~/dir")).status, 200)
        self.assertEqual((await self.get("tree", "/")).status, 200)
        self.assertEqual(
            (
                await self.client.get("/api/missing/files/tree", headers=self.headers)
            ).status,
            404,
        )
        for data, mime in [
            (b"GIF89a", "image/gif"),
            (b"RIFF1234WEBP", "image/webp"),
            (b"\xff\xd8\xff", "image/jpeg"),
            (b"<svg/>", None),
        ]:
            (self.root / "test").write_bytes(data)
            self.assertEqual(
                (await (await self.get("preview", "test")).json())["image"], mime
            )

    async def test_preview(self):
        name = "dir/中文 #& 'foo'.txt"
        text = "a" * (LIMIT - 1) + "汉字"
        (self.root / name).write_text(text)
        info = await (await self.get("preview", name)).json()
        self.assertTrue(info["truncated"])
        self.assertEqual(info["text"], text[:-2])
        res = await self.get("download", name)
        self.assertEqual(await res.read(), text.encode())
        self.assertIn("attachment", res.headers["Content-Disposition"])
        for payload in (b"", b"\xff", b"a\x00b", os.urandom(2 << 20)):
            (self.root / name).write_bytes(payload)
            info = await (await self.get("preview", name)).json()
            self.assertEqual(info["text"], None if payload else "")
            self.assertEqual(await (await self.get("download", name)).read(), payload)

    async def write(self, action, path, size=0):
        ws = await self.client.ws_connect(
            "/api/local/files/write", headers={**self.headers, "Origin": server.origin}
        )
        await ws.send_json({"action": action, "path": path, "size": size})
        return ws

    async def test_expired_upload(self):
        server.sessions["ok"] = time.monotonic() + 0.8
        ws = await self.write("upload", "expired", 1)
        await ws.receive_json()
        await ws.send_bytes(b"x")
        self.assertEqual((await ws.receive_json())["received"], 1)
        await asyncio.sleep(0.9)
        self.assertEqual((await self.get()).status, 401)
        try:
            await ws.send_str("commit")
        except ConnectionError:
            pass
        await asyncio.wait_for(ws.receive(), 2)
        self.assertTrue(ws.closed)
        self.assertFalse((self.root / "expired").exists())
        self.assertEqual(files.slots._value, 4)

    async def test_https_ssh_upload_binding(self):
        registry = self.client.server.app[server.REGISTRY]
        registry.allowed = ["dev"]
        url = "https://rex.example.test"
        registry.https = HttpsTargets([url])
        registry.rows["other"] = {
            "alias": None,
            "url": url,
            "fileSSH": "dev",
            "enabled": True,
            "label": "Test",
            "icon": "chip",
            "color": "rose",
        }

        async def update(action, **kwargs):
            await registry.update(
                dict(action=action, id="other", revision=registry.revision, **kwargs)
            )

        with (
            patch.object(files, "command", return_value=files.LOCAL),
            patch.object(registry, "check_file_ssh"),
        ):
            for name in ("rename", "rebind"):
                ws = await self.client.ws_connect(
                    "/api/other/files/write",
                    headers={**self.headers, "Origin": server.origin},
                )
                await ws.send_json({"action": "upload", "path": name, "size": 1})
                await ws.receive_json()
                await ws.send_bytes(b"x")
                await ws.receive_json()
                if name == "rename":
                    await update("rename", label="New name")
                    await update("appearance", color="blue")
                else:
                    await update("fileSSH", fileSSH=None)
                    await update("fileSSH", fileSSH="dev")
                await ws.send_str("commit")
                await ws.receive()
                await ws.close()
                self.assertEqual((self.root / name).exists(), name == "rename")

    async def test_upload_revocation(self):
        registry = self.client.server.app[server.REGISTRY]
        registry.allowed = ["dev"]
        with patch.object(files, "command", return_value=files.LOCAL):
            for op in ("disable", "remove"):
                registry.rows["other"] = {
                    "alias": "dev",
                    "enabled": True,
                    "label": "test",
                }
                ws = await self.client.ws_connect(
                    "/api/other/files/write",
                    headers={**self.headers, "Origin": server.origin},
                )
                await ws.send_json({"action": "upload", "path": op, "size": 1})
                await ws.receive_json()
                await ws.send_bytes(b"x")
                await ws.receive_json()

                async def revoke(op=op):
                    await registry.update(
                        {"action": op, "id": "other", "revision": registry.revision}
                    )
                    if op == "disable":
                        await registry.update(
                            {
                                "action": "enable",
                                "id": "other",
                                "revision": registry.revision,
                            }
                        )

                await asyncio.wait_for(asyncio.gather(revoke(), ws.receive()), 3)
                self.assertTrue(ws.closed)
                self.assertFalse((self.root / op).exists())
                self.assertEqual((await self.get()).status, 200)

    async def test_upload(self):
        ws = await self.write("mkdir", "新目录")
        self.assertTrue((await ws.receive_json())["done"])
        ws = await self.write("mkdir", "新目录")
        self.assertEqual((await ws.receive_json())["error"], 409)
        for name in ("link", "escape", "alias"):
            ws = await self.write("upload", name + "/file")
            self.assertEqual((await ws.receive_json())["error"], 403)
        for action in ("cancel", "race", "commit"):
            path = "新目录/" + action
            ws = await self.write("upload", path, 3)
            self.assertEqual((await ws.receive_json())["received"], 0)
            await ws.send_bytes(b"abc")
            self.assertEqual((await ws.receive_json())["received"], 3)
            self.assertFalse((self.root / path).exists())
            if action == "cancel":
                await ws.close()
                self.assertEqual(list((self.root / "新目录").iterdir()), [])
                continue
            if action == "race":
                (self.root / path).write_text("external")
            await ws.send_str("commit")
            reply = await ws.receive_json()
            if action == "race":
                self.assertEqual(reply["error"], 409)
                self.assertEqual((self.root / path).read_text(), "external")
            else:
                self.assertTrue(reply["done"])
                self.assertEqual((self.root / path).read_bytes(), b"abc")

    async def test_save(self):
        path = self.root / "dir" / "text"
        path.write_text("original")
        path.chmod(0o750)

        async def save(base, value):
            return await self.client.post(
                "/api/local/files/save?path=dir/text",
                json={"base": base, "text": value},
                headers={**self.headers, "Origin": server.origin},
            )

        async def version():
            return (await (await self.get("preview", "dir/text")).json())["version"]

        base = await version()
        path.write_text("external")
        self.assertEqual((await save(base, "draft")).status, 409)
        self.assertEqual(path.read_text(), "external")
        base = await version()
        with path.open() as old:
            res = await save(base, "中文" * 10000)
            self.assertEqual(res.status, 200)
            self.assertEqual(old.read(), "external")
        self.assertEqual(path.stat().st_mode & 0o777, 0o750)
        self.assertEqual(path.read_text(), "中文" * 10000)
        self.assertEqual((await save(base, "stale")).status, 409)
        base = (await res.json())["version"]
        self.assertEqual(base, await version())
        path.unlink()
        self.assertEqual((await save(base, "gone")).status, 409)
        path.symlink_to(self.root.parent / "outside")
        self.assertEqual((await save(base, "no")).status, 403)
        self.assertEqual((self.root.parent / "outside").read_text(), "outside")
        self.assertEqual(list(path.parent.iterdir()), [path])
