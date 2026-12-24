"""A task can revisit a diff after the branch advances."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import git_review
from ade.endpoint import HostError
from ade.host import settings
from machines import Machines
from tests.ade_fixture import host_at
from tests.git_fixture import git, repository
from tests.web_client import signed_in_client


class GitEvidence(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.enterContext(
            patch.dict(
                os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull
            )
        )
        self.repo = root / "repo"
        registry = Machines(
            {"ade_hosts": {"studio": {"socket": str(root / "host.sock")}}},
            root / "machines.json",
        )
        self.endpoint = registry.ade["studio"]
        self.client, self.headers = await signed_in_client(self, registry)

    async def diff(self, base=None, previous=None):
        params = {"path": str(self.repo), "file": "app.py"}
        if base:
            params["base"] = base
        async with self.client.request(
            "POST" if previous is not None else "GET",
            "/api/local/files/git-diff",
            params=params,
            data=previous,
            headers=self.headers,
        ) as response:
            self.assertEqual(response.status, 200)
            return await response.json()

    async def listing(self, params, *, host="local", status=200):
        async with self.client.get(
            f"/api/{host}/files/git-files", params=params, headers=self.headers
        ) as response:
            self.assertEqual(response.status, status, await response.text())
            if status == 200:
                return await response.json()

    async def test_working_files_are_literal_tracked_first_and_repository_wide(self):
        root = self.repo.parent
        self.assertEqual(
            await self.listing({"path": str(root)}), {"repo": False, "items": []}
        )
        repository(self.repo)
        (self.repo / ".git/info/exclude").write_text("*.log\n")
        (self.repo / "ignored.log").touch()
        (self.repo / "zz").touch()
        git(self.repo, "add", "zz")
        nested = self.repo / "sub"
        nested.mkdir()
        alias = root / "alias"
        alias.symlink_to(nested)
        special = "路径 [v1]\t\nname:12"
        (nested / special).touch()
        (nested / os.fsdecode(b"bad-\xff")).touch()
        (nested / "a\\b").touch()
        (self.repo / "a.txt").touch()
        expected = {
            "repo": True,
            "root": str(self.repo),
            "items": ["app.py", "zz", "a.txt", "sub/" + special],
            "truncated": False,
        }
        params = {"path": str(alias)}
        self.assertEqual(await self.listing(params), expected)
        async with host_at(root, root / "unused.sock", {}):
            self.assertEqual(await self.listing(params, host="studio"), expected)
            (nested / special).unlink()
            current = await self.listing(params, host="studio")
            self.assertEqual(current["items"], expected["items"][:-1])

    async def test_working_files_require_one_absolute_path_before_forwarding(self):
        path = str(self.repo)
        for invalid in (
            {},
            {"path": "."},
            {"path": path + "/../repo"},
            {"path": path + "/x\\y"},
            {"path": path, "head": "a" * 40},
            {"path": path, "base": "b" * 40},
            [("path", path), ("path", path)],
        ):
            with self.subTest(invalid=invalid):
                await self.listing(invalid, host="studio", status=400)
        await self.listing({"path": str(self.repo.parent / "missing")}, status=404)

    async def test_working_files_share_limits_and_keep_index_on_walk_timeout(self):
        repository(self.repo)
        params = {"path": str(self.repo)}
        (self.repo / "abc").touch()
        (self.repo / "xyz").touch()
        with patch.object(git_review, "PATH_LIMIT", len(b"app.py\0abc\0xy")):
            result = await self.listing(params)
            self.assertEqual(result["items"], ["app.py", "abc"])
            self.assertTrue(result["truncated"])
        with patch.object(git_review, "MAX_PATHS", 2):
            self.assertEqual(await self.listing(params), result)
        run = git_review.run_git

        async def timeout(*args, **kwargs):
            if "--others" in args:
                self.assertLessEqual(kwargs["timeout"], 2)
                return None, b""
            return await run(*args, **kwargs)

        with patch.object(git_review, "run_git", timeout):
            result = await self.listing(params)
            self.assertEqual(result["items"], ["app.py"])
            self.assertTrue(result["truncated"])
        with patch.object(git_review, "run_git", return_value=(None, b"")):
            await self.listing(params, status=503)

    def test_working_files_filter_invalid_paths_and_duplicate_index_entries(self):
        names = {}
        raw = (
            b"file\0file\0.git/config\0/sub\0../x\0dir/./x\0dir//x\0"
            + b"a/" * 2045
            + b"last\0end\0incomplete"
        )
        self.assertTrue(git_review.collect_paths("/repo", names, raw, len(raw)))
        self.assertEqual(list(names), ["file", "end"])

    async def test_head_moves_between_lookup_and_patch(self):
        repository(self.repo)
        base = git(self.repo, "rev-parse", "HEAD")
        run = git_review.run_git

        async def advance(*args, **kwargs):
            result = await run(*args, **kwargs)
            if "rev-parse" in args and "HEAD" in args:
                git(self.repo, "commit", "-qam", "Advance HEAD")
            return result

        with patch.object(git_review, "run_git", advance):
            original = await self.diff()
        self.assertEqual(original["base"], base)
        self.assertIn("-value = 1", original["diff"])
        self.assertIn("+value = 2", original["diff"])
        current = await self.diff()
        self.assertNotEqual(current["base"], base)
        self.assertEqual(current["diff"], "")
        reopened = await self.diff(base)
        self.assertEqual(reopened["base"], base)
        self.assertEqual(reopened["diff"], original["diff"])

    async def test_reviewed_text_has_no_git_base(self):
        repository(self.repo)
        previous = await self.diff(git(self.repo, "rev-parse", "HEAD"), b"reviewed\n")
        self.assertIn("-reviewed", previous["diff"])
        self.assertNotIn("base", previous)

    async def test_untracked_and_first_commit_share_an_empty_tree(self):
        self.repo.mkdir()
        git(self.repo, "init", "-qb", "main", "--object-format=sha256")
        git(self.repo, "config", "user.name", "Fixture")
        git(self.repo, "config", "user.email", "fixture@example.com")
        (self.repo / "app.py").write_text("value = 1\n")
        original = await self.diff()
        base = original["base"]
        self.assertRegex(base, r"^[0-9a-f]{64}$")
        self.assertEqual(git(self.repo, "cat-file", "-t", base), "tree")
        self.assertIn("+value = 1", original["diff"])
        self.assertEqual((await self.diff(base))["diff"], original["diff"])
        git(self.repo, "add", "app.py")
        git(self.repo, "commit", "-qm", "First commit")
        self.assertEqual((await self.diff())["diff"], "")
        self.assertIn("+value = 1", (await self.diff(base))["diff"])

    def revisions(self):
        return {
            "path": str(self.repo),
            "base": git(self.repo, "rev-parse", "HEAD^"),
            "head": git(self.repo, "rev-parse", "HEAD"),
        }

    async def compare(self, params, *, host="local", status=200, method="GET"):
        action = "git-diff" if "file" in params else "git-status"
        async with self.client.request(
            method,
            f"/api/{host}/files/{action}",
            params=params,
            headers=self.headers,
        ) as response:
            self.assertEqual(response.status, status, await response.text())
            if status == 200:
                return await response.json()

    async def test_host_git_is_scoped_and_old_git_rejects_only_fixed_comparisons(self):
        repository(self.repo)
        git(self.repo, "commit", "-qam", "Review")
        params = self.revisions()
        (self.repo / "app.py").write_text("value = 8\n")
        root = self.repo.parent
        binary = root / "git for host"
        binary.write_text(
            "#!/bin/sh\n"
            'for a do case "$a" in --attr-source=*) exit 129;; esac; done\n'
            'exec git "$@"\n'
        )
        config = root / "host.json"
        for bad in (None, "git", str(root), str(binary)):
            config.write_text(json.dumps({"git_bin": bad, "state_dir": str(root)}))
            with self.assertRaisesRegex(SystemExit, "git_bin"):
                settings(config)
        binary.chmod(0o700)
        cfg, _ = settings(config)
        async with host_at(root, root / "unused.sock", {}, git_bin=cfg["git_bin"]):
            for options in (params, dict(params, file="app.py")):
                await self.compare(options, host="studio", status=501)
            live = await self.compare(
                {"path": str(self.repo), "file": "app.py"}, host="studio"
            )
            self.assertIn("+value = 8", live["diff"])
            other = await self.compare(dict(params, file="app.py"))
            self.assertIn("+value = 2", other["diff"])
            self.assertNotIn("value = 8", other["diff"])

    async def test_fixed_commits_ignore_head_index_attributes_and_working_files(self):
        # Git 2.41+ can read attributes from the reviewed commit itself.
        repository(self.repo)
        attributes = self.repo / ".gitattributes"
        attributes.write_text("*.py diff=review\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "Review")
        params = self.revisions()
        git(self.repo, "config", "diff.external", "false")
        git(self.repo, "config", "diff.review.textconv", "false")
        file = self.repo / "app.py"
        file.write_text("later commit\n")
        git(self.repo, "commit", "-qam", "Advance HEAD")
        attributes.write_text("*.py -diff\n")
        git(self.repo, "add", ".gitattributes")
        git(self.repo, "config", "core.attributesFile", ".gitattributes")
        git(self.repo, "config", "diff.orderFile", "missing-working-file")
        git(self.repo, "replace", params["head"], params["base"])
        private = self.repo.parent / "outside"
        private.write_text("private\n")
        file.unlink()
        file.symlink_to(private)
        (self.repo / "untracked").write_text("local\n")
        expected = {
            "repo": True,
            "root": str(self.repo),
            "base": params["base"],
            "head": params["head"],
            "truncated": False,
        }
        with (
            patch.object(git_review, "stamp", side_effect=AssertionError),
            patch.object(git_review, "review_text", side_effect=AssertionError),
        ):
            status = await self.compare(params)
            self.assertEqual(
                status.pop("items"),
                [
                    {"path": ".gitattributes", "status": "A"},
                    {"path": "app.py", "status": "M"},
                ],
            )
            self.assertEqual(status, expected)
            change = await self.compare(dict(params, file="app.py"))
            text = change.pop("diff")
            self.assertEqual(change, dict(expected, file="app.py"))
            self.assertIn("-value = 1\n+value = 2", text)
            self.assertNotIn("later commit", text)
            self.assertNotIn("private", text)
            self.assertEqual(
                (await self.compare(dict(params, file="untracked")))["diff"], ""
            )

    async def test_literal_file_rename_and_limits(self):
        repository(self.repo)
        literal = ":(glob)*"
        (self.repo / "app.py").rename(self.repo / literal)
        (self.repo / "app.py").mkdir()
        (self.repo / "app.py" / "child").write_text("nested\n")
        (self.repo / "large").write_text("x" * git_review.DIFF_LIMIT)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "Replace file with folder")
        params = self.revisions()
        listing = await self.compare(params)
        self.assertEqual(
            {x["path"]: x["status"] for x in listing["items"]},
            {literal: "A", "app.py": "D", "app.py/child": "A", "large": "A"},
        )
        with patch.object(git_review, "MAX_FILES", 2):
            listing = await self.compare(params)
            self.assertTrue(listing["truncated"])
            self.assertEqual(len(listing["items"]), 2)
        new = await self.compare(dict(params, file=literal))
        self.assertIn("+value = 2", new["diff"])
        self.assertNotIn("nested", new["diff"])
        deleted = await self.compare(dict(params, file="app.py"))
        self.assertIn("-value = 1", deleted["diff"])
        self.assertNotIn("nested", deleted["diff"])
        large = await self.compare(dict(params, file="large"))
        self.assertTrue(large["truncated"])
        self.assertEqual(len(large["diff"]), git_review.DIFF_LIMIT)

    async def test_only_exact_commit_pairs_and_root_are_accepted(self):
        repository(self.repo)
        git(self.repo, "commit", "-qam", "Review")
        params = self.revisions()
        git(self.repo, "tag", "-a", "release", "-m", "Annotated tag")
        git(self.repo, "branch", "f" * 40)
        for invalid in (
            {"head": params["head"], "path": str(self.repo)},
            dict(params, base="HEAD"),
            dict(params, head=""),
            dict(params, head=params["head"][:12]),
            dict(params, path="."),
            dict(params, file="../outside"),
            dict(params, file="/app.py"),
            dict(params, file=".git/config"),
            [*params.items(), ("head", params["base"])],
        ):
            with self.subTest(invalid=invalid):
                await self.compare(invalid, status=400)
        for host in ("local", "studio"):
            await self.compare(
                dict(params, file="app.py"), host=host, method="POST", status=400
            )
        for invalid in (
            "f" * 40,
            git(self.repo, "rev-parse", "release"),
            git(self.repo, "rev-parse", "HEAD^{tree}"),
        ):
            for side in ("base", "head"):
                await self.compare({**params, side: invalid}, status=409)
        for path in (self.repo / "app.py", self.repo.parent):
            await self.compare(dict(params, path=str(path)), status=404)

    async def test_sha256_diverging_commits_over_private_host(self):
        self.repo.mkdir()
        git(self.repo, "init", "-qb", "main", "--object-format=sha256")
        git(self.repo, "config", "user.name", "Fixture")
        git(self.repo, "config", "user.email", "fixture@example.com")
        git(self.repo, "commit", "--allow-empty", "-qm", "Common")
        file = self.repo / "note"
        file.write_text("main\n")
        git(self.repo, "add", "note")
        git(self.repo, "commit", "-qm", "Main")
        git(self.repo, "switch", "-qc", "other", "HEAD^")
        file.write_text("side\n")
        git(self.repo, "add", "note")
        git(self.repo, "commit", "-qm", "Other")
        params = dict(self.revisions(), base=git(self.repo, "rev-parse", "main"))
        root = self.repo.parent
        async with host_at(root, root / "unused.sock", {}):
            status = await self.compare(params, host="studio")
            self.assertEqual(status["items"], [{"path": "note", "status": "M"}])
            change = await self.compare(dict(params, file="note"), host="studio")
            self.assertIn("-main\n+side", change["diff"])
            for side in ("base", "head"):
                self.assertEqual(change[side], params[side])
                await self.compare(
                    {**params, side: params[side][:40]}, host="studio", status=409
                )
            with self.assertRaises(HostError) as error:
                await self.endpoint.request(
                    "files/commits/git-status", path=str(self.repo), base=params["base"]
                )
            self.assertEqual(error.exception.status, 400)
