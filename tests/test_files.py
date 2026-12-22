import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import files
import server
from file_worker import LIMIT
from machines import HttpsTargets, Machines
from tests.git_fixture import git, repository
from tests.web_client import signed_in_client


class Files(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root = base / "src"
        root.mkdir()
        (base / "outside").write_text("outside")
        (root / "dir").mkdir()
        (root / "link").symlink_to(base / "outside")
        (root / "alias").symlink_to(root / "dir")
        (root / "escape").symlink_to(base)
        os.mkfifo(root / "pipe")
        source = (
            Path("file_worker.py")
            .read_text()
            .replace('HOME = os.path.expanduser("~")', "HOME = " + repr(str(root)))
        )
        self.enterContext(
            patch.object(files, "LOCAL", (sys.executable, "-IBS", "-c", source))
        )
        self.registry = Machines({}, base / "state.json")
        self.client, self.headers = await signed_in_client(self, self.registry)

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

    async def identities(self):
        rows = (await (await self.get()).json())["items"]
        return {row["name"]: row["identity"] for row in rows}

    async def change(self, action, path, *, status=200, **body):
        response = await self.client.post(
            "/api/local/files/" + action,
            params={"path": str(path)},
            json=body,
            headers=self.headers,
        )
        self.assertEqual(response.status, status, action)
        return response

    async def delete(self, path, identity, status=200):
        return await self.change(
            "delete",
            path,
            identity=identity,
            confirm=str(path),
            permanent=True,
            status=status,
        )

    async def test_partial_directory_delete(self):
        folder = self.root / "dir"
        child = folder / "file"
        child.touch()
        token = (await self.identities())["dir"]
        stale = await self.delete(folder, "stale", status=412)
        self.assertEqual(stale.headers["X-Delete-State"], "unstarted")
        self.assertTrue(child.exists())
        # Fail the final rmdir after the child has already been unlinked.
        *args, source = files.LOCAL
        source = source.replace(
            "os.rmdir(name, dir_fd=parent)", "raise OSError(errno.EXDEV, 'mount')"
        )
        with patch.object(files, "LOCAL", (*args, source)):
            res = await self.delete(folder, token, status=422)
        self.assertEqual(res.headers["X-Delete-State"], "partial")
        self.assertFalse(child.exists())
        self.assertTrue(folder.exists())

    async def test_entry_changes(self):
        folder = self.root / "dir"
        (folder / "keep").write_text("safe")
        target = self.root / "draft"
        target.write_text("old")
        items = await self.identities()
        token = items["draft"]
        for name in ("..", "dir/a", "/outside", "", r"a\b", "a\b"):
            with self.subTest(name=name):
                await self.change(
                    "rename", target, identity=token, name=name, status=400
                )
        await self.change("rename", target, identity=token, name="dir", status=409)
        await self.change(
            "rename",
            self.root / "link",
            identity=items["link"],
            name="dest",
            status=403,
        )
        await self.change("delete", target, identity=token, status=400)
        await self.change(
            "delete", target, identity=token, confirm=str(target), status=400
        )
        self.assertTrue(target.exists())
        target.write_text("external edit")
        await self.delete(target, token, status=412)
        self.assertEqual(target.read_text(), "external edit")
        renamed = self.root / "新目录"
        await self.change("rename", folder, identity=items["dir"], name=renamed.name)
        (renamed / "nested").mkdir()
        (renamed / "nested" / "link").symlink_to(self.root.parent)
        deleted = await self.delete(renamed, items["dir"])
        self.assertFalse(renamed.exists())
        self.assertEqual((await deleted.json())["path"], str(renamed))
        self.assertEqual(target.read_text(), "external edit")
        self.assertFalse((self.root / ".rex-web-trash").exists())
        await self.delete(target, (await self.identities())["draft"])
        self.assertFalse(target.exists())
        self.assertFalse((self.root / ".rex-web-trash").exists())

    async def test_methods(self):
        url = "/api/local/files/tree"
        anonymous = await self.client.get(url, headers={"Host": self.headers["Host"]})
        self.assertEqual(anonymous.status, 401)
        self.assertEqual((await self.get()).status, 200)
        await self.change("tree", "", status=405)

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
        await self.change("save", absolute, base=info["version"], text="edited")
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

    async def write(self, action, path, size=0, host="local"):
        ws = await self.client.ws_connect(
            f"/api/{host}/files/write",
            headers=self.headers,
        )
        await ws.send_json({"action": action, "path": path, "size": size})
        return ws

    async def stage(self, name, host="local", data=b"x"):
        ws = await self.write("upload", name, len(data), host)
        self.assertEqual((await ws.receive_json())["received"], 0)
        await ws.send_bytes(data)
        self.assertEqual((await ws.receive_json())["received"], len(data))
        return ws

    async def update_host(self, action, **fields):
        await self.registry.update(
            dict(action=action, id="other", revision=self.registry.revision, **fields)
        )

    async def test_expired_upload(self):
        server.sessions["ok"] = time.monotonic() + 0.8
        ws = await self.stage("expired")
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

    async def test_upload_revocation(self):
        url = "https://lab.test"
        self.registry.https = HttpsTargets([url])
        for op in ("disable", "remove"):
            self.registry.rows["other"] = {
                "url": url,
                "label": "Other",
                "enabled": True,
            }
            ws = await self.client.ws_connect(
                "/api/other/native/write", headers=self.headers
            )
            await ws.send_json({"action": "upload", "path": "~/draft", "size": 1})
            self.assertEqual(await ws.receive_json(), {"received": 0})
            await ws.send_bytes(b"x")
            self.assertEqual(await ws.receive_json(), {"received": 1})
            await self.update_host("rename", label="Remote")
            self.assertFalse(ws.closed)
            async with asyncio.timeout(3):
                await asyncio.gather(self.update_host(op), ws.receive())
            if op == "disable":
                await self.update_host("enable")
            self.assertTrue(ws.closed)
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
            ws = await self.stage(path, data=b"abc")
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

        async def version():
            return (await (await self.get("preview", "dir/text")).json())["version"]

        base = await version()
        path.write_text("external")
        await self.change("save", "dir/text", base=base, text="draft", status=409)
        self.assertEqual(path.read_text(), "external")
        base = await version()
        with path.open() as old:
            res = await self.change("save", "dir/text", base=base, text="中文" * 10000)
            self.assertEqual(old.read(), "external")
        self.assertEqual(path.stat().st_mode & 0o777, 0o750)
        self.assertEqual(path.read_text(), "中文" * 10000)
        await self.change("save", "dir/text", base=base, text="stale", status=409)
        base = (await res.json())["version"]
        self.assertEqual(base, await version())
        path.unlink()
        await self.change("save", "dir/text", base=base, text="gone", status=409)
        path.symlink_to(self.root.parent / "outside")
        await self.change("save", "dir/text", base=base, text="no", status=403)
        self.assertEqual((self.root.parent / "outside").read_text(), "outside")
        self.assertEqual(list(path.parent.iterdir()), [path])

    async def test_git_status_and_diff(self):
        non_repo = await self.client.get(
            "/api/local/files/git-status",
            params={"path": str(self.root)},
            headers=self.headers,
        )
        self.assertEqual(non_repo.status, 200)
        self.assertEqual((await non_repo.json())["repo"], False)

        repo = self.root / "repo"
        await asyncio.to_thread(repository, repo)
        (repo / "notes.txt").write_text("hello\n")

        status = await self.client.get(
            "/api/local/files/git-status",
            params={"path": str(repo)},
            headers=self.headers,
        )
        self.assertEqual(status.status, 200)
        payload = await status.json()
        self.assertTrue(payload["repo"])
        by_path = {item["path"]: item["status"] for item in payload["items"]}
        self.assertEqual(by_path.get("app.py"), " M")
        self.assertEqual(by_path.get("notes.txt"), "??")

        diff_mod = await self.client.get(
            "/api/local/files/git-diff",
            params={"path": str(repo), "file": "app.py"},
            headers=self.headers,
        )
        self.assertEqual(diff_mod.status, 200)
        diff_text = (await diff_mod.json())["diff"]
        self.assertIn("-value = 1", diff_text)
        self.assertIn("+value = 2", diff_text)

        diff_new = await self.client.get(
            "/api/local/files/git-diff",
            params={"path": str(repo), "file": "notes.txt"},
            headers=self.headers,
        )
        self.assertEqual(diff_new.status, 200)
        self.assertIn("+hello", (await diff_new.json())["diff"])

        for bad in ("../outside", "/etc/passwd", "a/../app.py"):
            res = await self.client.get(
                "/api/local/files/git-diff",
                params={"path": str(repo), "file": bad},
                headers=self.headers,
            )
            self.assertEqual(res.status, 400, bad)

        (repo / "escape_link").symlink_to(self.root.parent / "outside")
        escaped = await self.client.get(
            "/api/local/files/git-diff",
            params={"path": str(repo), "file": "escape_link"},
            headers=self.headers,
        )
        self.assertEqual(escaped.status, 403)

        missing = await self.client.get(
            "/api/local/files/git-diff",
            params={"path": str(repo), "file": "does-not-exist.py"},
            headers=self.headers,
        )
        self.assertEqual(missing.status, 200)
        self.assertEqual((await missing.json())["diff"], "")

        (repo / "blob.bin").write_bytes(b"\x00\x01\x02binary")
        binary = await self.client.get(
            "/api/local/files/git-diff",
            params={"path": str(repo), "file": "blob.bin"},
            headers=self.headers,
        )
        self.assertEqual(binary.status, 200)
        self.assertTrue((await binary.json())["repo"])

    async def test_review_base_literal_paths_and_limits(self):
        repo = self.root / "project"
        await asyncio.to_thread(repository, repo)
        base = git(repo, "rev-parse", "HEAD")
        git(repo, "commit", "-qam", "Sample update")
        path = repo / ":(glob)*"
        path.write_text("literal path\n")
        (repo / "extra").write_text("separate\n")

        async def diff(name, previous=None, ref=base):
            return await self.client.request(
                "POST" if previous is not None else "GET",
                "/api/local/files/git-diff",
                headers=self.headers,
                params={"path": str(repo), "file": name, "base": ref},
                data=previous,
            )

        response = await self.client.get(
            "/api/local/files/git-status",
            headers=self.headers,
            params={"path": str(repo), "base": base},
        )
        changes = (await response.json())["items"]
        self.assertEqual(
            {item["path"] for item in changes}, {"app.py", path.name, "extra"}
        )
        text = await (await diff(path.name)).json()
        self.assertIn("+literal path", text["diff"])
        self.assertNotIn("separate", text["diff"])
        self.assertEqual(text["snapshot"], "literal path\n")
        previous = await (await diff("app.py", b"value = 42\n")).json()
        self.assertIn("-value = 42", previous["diff"])
        self.assertIn("+value = 2", previous["diff"])
        self.assertEqual((await diff("app.py", ref="--help")).status, 400)
        self.assertEqual((await diff("app.py", b"\0")).status, 400)
        self.assertEqual((await diff("app.py", b"x" * (LIMIT + 1))).status, 413)
        self.assertEqual((await diff(".git/config")).status, 400)
        (repo / "link").symlink_to(repo / "app.py")
        self.assertEqual((await diff("link", b"old")).status, 403)
        path.write_bytes(b"change\n" * 40000)
        large = await (await diff(path.name)).json()
        self.assertIsNone(large["snapshot"])
        self.assertTrue(large["truncated"])
        self.assertLessEqual(len(large["diff"]), 256 * 1024)
