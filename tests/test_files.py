import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import files
import server
from tests.ade_fixture import ade_registry, host_at
from tests.git_fixture import git, repository
from tests.web_client import signed_in_client

LIMIT = 128 << 10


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
        with patch.dict(os.environ, HOME=str(root)):
            socket = await self.enterAsyncContext(
                host_at(base / "host", base / "unused.sock", {})
            )
        self.registry = ade_registry(base, socket)
        self.client, self.headers = await signed_in_client(self, self.registry)

    async def get(self, action="tree", path=""):
        return await self.client.get(
            "/api/studio/files/" + action, params={"path": path}, headers=self.headers
        )

    async def test_terminal_tree_uses_the_selected_cwd_and_filter(self):
        target = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        row = {"cwd": str(self.root / "dir")}
        (self.root / "dir" / "hello world").touch()
        (self.root / "dir" / "other").touch()
        params = {
            "session_id": "term:" + target,
            "block_id": target,
            "path": "",
            "prefix": "HELLO",
        }
        url = "/api/studio/terminal/tree"
        with patch("ade.gateway.describe", return_value=row) as describe:
            invalid = await self.client.get(
                url, params={**params, "path": "../outside"}, headers=self.headers
            )
            self.assertEqual(invalid.status, 400)
            describe.assert_not_awaited()
            response = await self.client.get(url, params=params, headers=self.headers)
            self.assertEqual(response.status, 200)
            result = await response.json()
            self.assertEqual(result["path"], row["cwd"])
            self.assertEqual(
                [item["name"] for item in result["items"]], ["hello world"]
            )
            self.assertFalse(result["truncated"])
            describe.assert_awaited_once_with(
                self.registry.ade["studio"], params["session_id"], target
            )
            params["block_id"] = "different"
            response = await self.client.get(url, params=params, headers=self.headers)
            self.assertEqual(response.status, 400)
            describe.assert_awaited_once()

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
            "/api/studio/files/" + action,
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

    async def test_stale_directory_delete(self):
        folder = self.root / "dir"
        child = folder / "file"
        child.touch()
        stale = await self.delete(folder, "stale", status=412)
        self.assertEqual(stale.headers["X-Delete-State"], "unstarted")
        self.assertTrue(child.exists())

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
        entries = set(self.root.iterdir())
        deleted = await self.delete(renamed, items["dir"])
        self.assertFalse(renamed.exists())
        self.assertEqual((await deleted.json())["path"], str(renamed))
        self.assertEqual(target.read_text(), "external edit")
        self.assertEqual(set(self.root.iterdir()), entries - {renamed})
        await self.delete(target, (await self.identities())["draft"])
        self.assertFalse(target.exists())
        self.assertEqual(set(self.root.iterdir()), entries - {renamed, target})

    async def test_methods(self):
        url = "/api/studio/files/tree"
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

    async def write(self, action, path, size=0, host="studio"):
        ws = await self.client.ws_connect(
            f"/api/{host}/files/write",
            headers=self.headers,
        )
        await ws.send_json({"action": action, "path": path, "size": size})
        return ws

    async def stage(self, name, host="studio", data=b"x"):
        ws = await self.write("upload", name, len(data), host)
        self.assertEqual((await ws.receive_json())["received"], 0)
        await ws.send_bytes(data)
        self.assertEqual((await ws.receive_json())["received"], len(data))
        return ws

    async def test_expired_upload(self):
        self.client.server.app[server.LOGINS].sessions["ok"] = time.monotonic() + 0.8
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
        slots = self.client.server.app[files.UPLOAD_SLOTS]
        async with asyncio.timeout(1), slots, slots, slots, slots:
            self.assertTrue(slots.locked())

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
            "/api/studio/files/git-status",
            params={"path": str(self.root)},
            headers=self.headers,
        )
        self.assertEqual(non_repo.status, 200)
        self.assertEqual((await non_repo.json())["repo"], False)

        repo = self.root / "repo"
        await asyncio.to_thread(repository, repo)
        (repo / "notes.txt").write_text("hello\n")

        status = await self.client.get(
            "/api/studio/files/git-status",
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
            "/api/studio/files/git-diff",
            params={"path": str(repo), "file": "app.py"},
            headers=self.headers,
        )
        self.assertEqual(diff_mod.status, 200)
        diff_text = (await diff_mod.json())["diff"]
        self.assertIn("-value = 1", diff_text)
        self.assertIn("+value = 2", diff_text)

        diff_new = await self.client.get(
            "/api/studio/files/git-diff",
            params={"path": str(repo), "file": "notes.txt"},
            headers=self.headers,
        )
        self.assertEqual(diff_new.status, 200)
        self.assertIn("+hello", (await diff_new.json())["diff"])

        for bad in ("../outside", "/etc/passwd", "a/../app.py"):
            res = await self.client.get(
                "/api/studio/files/git-diff",
                params={"path": str(repo), "file": bad},
                headers=self.headers,
            )
            self.assertEqual(res.status, 400, bad)

        (repo / "escape_link").symlink_to(self.root.parent / "outside")
        escaped = await self.client.get(
            "/api/studio/files/git-diff",
            params={"path": str(repo), "file": "escape_link"},
            headers=self.headers,
        )
        self.assertEqual(escaped.status, 403)

        missing = await self.client.get(
            "/api/studio/files/git-diff",
            params={"path": str(repo), "file": "does-not-exist.py"},
            headers=self.headers,
        )
        self.assertEqual(missing.status, 200)
        self.assertEqual((await missing.json())["diff"], "")

        (repo / "blob.bin").write_bytes(b"\x00\x01\x02binary")
        binary = await self.client.get(
            "/api/studio/files/git-diff",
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
                "/api/studio/files/git-diff",
                headers=self.headers,
                params={"path": str(repo), "file": name, "base": ref},
                data=previous,
            )

        response = await self.client.get(
            "/api/studio/files/git-status",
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
