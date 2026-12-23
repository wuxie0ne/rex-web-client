"""Checks at a reviewed commit use only disposable Git repositories."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aiohttp import web

import git_review
import worktrees
from tests.git_fixture import git, repository


class ReviewCheckout(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.enterContext(
            patch.dict(
                os.environ,
                GIT_CONFIG_GLOBAL=os.devnull,
                GIT_CONFIG_SYSTEM=os.devnull,
                GIT_ATTR_NOSYSTEM="1",
                HOME=str(self.root),
            )
        )
        self.source = self.root / "Author [one]"
        repository(self.source)
        self.base = git(self.source, "rev-parse", "HEAD")
        git(self.source, "commit", "-qam", "Reviewed")
        self.head = git(self.source, "rev-parse", "HEAD")
        self.dest = Path(str(self.source) + "-check-123456abcde0")
        self.authorize = Mock(return_value=None)

    def check(self, cwd):
        return worktrees.check_checkout(
            str(self.source), self.base, self.head, str(cwd)
        )

    def prepare(self, *, base=None, head=None, cwd=None):
        return worktrees.prepare_checkout(
            str(self.source),
            self.base if base is None else base,
            self.head if head is None else head,
            str(self.dest if cwd is None else cwd),
            authorize=self.authorize,
        )

    def error(self, reason):
        return self.assertRaisesRegex(worktrees.ReviewError, f"^{reason}$")

    async def record(self, source, checkout, head=None, *, cwd=None):
        self.assertEqual(
            await worktrees.inspect_record(
                str(self.source), self.base, self.head, str(cwd or self.dest)
            ),
            {"source": source, "checkout": checkout, "head": head},
        )

    async def test_record_distinguishes_the_fixed_range_from_the_live_checkout(self):
        await self.prepare()
        git(self.source, "commit", "--allow-empty", "-qm", "New work")
        (self.source / "app.py").write_text("author's edits")
        await self.record("ready", "ready", self.head)
        (self.dest / "extra").touch()
        await self.record("ready", "review_dirty", self.head)
        git(self.dest, "commit", "--allow-empty", "-qm", "New head")
        moved = git(self.dest, "rev-parse", "HEAD")
        await self.record("ready", "review_moved", moved)
        self.assertTrue((self.dest / "extra").exists())
        self.assertEqual(git(self.dest, "rev-parse", "HEAD"), moved)
        self.assertEqual((self.source / "app.py").read_text(), "author's edits")

    async def test_record_same_root_and_lost_range(self):
        # A normal Git status can write a refreshed file timestamp to the index.
        index = self.source / ".git/index"
        original = index.read_bytes()
        os.utime(self.source / "app.py", (1, 1))
        await self.record("ready", "ready", self.head, cwd=self.source)
        self.assertEqual(index.read_bytes(), original)
        (self.source / "app.py").write_text("edited")
        await self.record("ready", "review_dirty", self.head, cwd=self.source)
        self.base = "0" * len(self.head)
        await self.record("review_range", "review_range", cwd=self.source)

    async def test_record_checkout_survives_a_missing_or_repurposed_author(self):
        # Remove a linked author while the common repository stays in place.
        repo, self.source = self.source, self.root / "author"
        for path in (self.source, self.dest):
            git(repo, "worktree", "add", "-q", "--detach", path, self.head)
        git(repo, "worktree", "remove", self.source)
        await self.record("review_missing", "ready", self.head)
        repository(self.source)
        await self.record("review_range", "ready", self.head)
        git(repo, "worktree", "remove", self.dest)
        await self.record("review_range", "review_missing")
        self.assertFalse(self.dest.exists())

    async def test_record_rejects_an_unrelated_checkout_even_with_both_commits(self):
        await self.prepare()
        git(self.source, "worktree", "move", self.dest, self.root / "relocated")
        await self.record("ready", "review_missing")
        git(self.source, "clone", "-q", self.source, self.dest)
        await self.record("ready", "review_worktree")

    async def test_record_an_unavailable_root_does_not_hide_the_other(self):
        await self.prepare()
        run = git_review.run_git

        async def fail(*args, **kwargs):
            if path in args:
                if path == str(self.source):
                    raise TimeoutError
                return 129, b""
            return await run(*args, **kwargs)

        with patch("git_review.run_git", fail):
            path = str(self.source)
            await self.record("review_unavailable", "ready", self.head)
            path = str(self.dest)
            await self.record("ready", "review_git")

    async def test_record_rechecks_backlink_after_observing_dirty_status(self):
        await self.prepare()
        (self.dest / "extra").touch()
        private = Path(git(self.dest, "rev-parse", "--absolute-git-dir"))
        run = git_review.run_git

        async def change(*args, **kwargs):
            result = await run(*args, **kwargs)
            if "status" in args:
                (private / "gitdir").write_text(str(self.source / ".git") + "\n")
            return result

        with patch("git_review.run_git", change):
            await self.record("ready", "review_worktree")

    async def test_existing_checkout_allows_only_ignored_output(self):
        await self.check(self.source)
        git(self.source, "config", "status.showUntrackedFiles", "no")
        (self.source / ".git/info/exclude").write_text("build/\n")
        (self.source / "build").mkdir()
        (self.source / "build/output").write_text("ignored")
        await self.check(self.source)
        extra = self.source / "untracked"
        extra.touch()
        with self.error("review_dirty"):
            await self.check(self.source)
        extra.unlink()
        (self.source / "app.py").write_text("edited")
        with self.error("review_dirty"):
            await self.check(self.source)
        git(self.source, "add", "app.py")
        with self.error("review_dirty"):
            await self.check(self.source)

    async def test_detach_preserves_dirty_advanced_author_and_disables_hooks(self):
        git(self.source, "commit", "--allow-empty", "-qm", "New work")
        author = git(self.source, "rev-parse", "HEAD")
        (self.source / "app.py").write_text("unsaved work")
        marker = self.root / "hook-ran"
        hook = self.source / ".git/hooks/post-checkout"
        hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        hook.chmod(0o700)
        before = git(self.source, "show-ref", "--heads")
        await self.prepare()
        self.authorize.assert_called_once_with()
        self.assertEqual(git(self.dest, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.dest, "branch", "--show-current"), "")
        self.assertEqual(git(self.source, "show-ref", "--heads"), before)
        self.assertEqual(git(self.source, "rev-parse", "HEAD"), author)
        self.assertEqual((self.source / "app.py").read_text(), "unsaved work")
        self.assertFalse(marker.exists())
        await self.check(self.dest)
        with self.error("review_range"):
            await self.check(self.source)
        (self.dest / "artifact").touch()
        with self.error("review_dirty"):
            await self.check(self.dest)

    async def test_only_actual_registered_roots_in_the_same_repository(self):
        git(self.source, "worktree", "add", "-q", "--detach", self.dest, self.head)
        nested = self.dest / "nested"
        nested.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(self.dest)
        copy = self.root / "copy"
        copy.mkdir()
        (copy / ".git").write_bytes((self.dest / ".git").read_bytes())
        clone = self.root / "clone"
        git(self.source, "clone", "-q", self.source, clone)
        for invalid in (alias, copy, clone, nested):
            with self.subTest(path=invalid.name), self.error("review_worktree"):
                await self.check(invalid)
        with self.error("review_missing"):
            await self.check(self.root / "gone")

    async def test_a_registered_worktree_cannot_borrow_another_index(self):
        other = self.root / "Other"
        for path in (self.dest, other):
            git(self.source, "worktree", "add", "-q", "--detach", path, self.head)
        (self.dest / ".git").write_bytes((other / ".git").read_bytes())
        with self.error("review_worktree"):
            await self.check(self.dest)

    async def test_detached_sha256_checkout_ignores_replacement_objects(self):
        self.source = self.root / "sha256"
        self.dest = Path(str(self.source) + "-check-0000abcdef00")
        self.source.mkdir()
        git(self.source, "init", "-qb", "main", "--object-format=sha256")
        git(self.source, "config", "user.name", "Fixture")
        git(self.source, "config", "user.email", "fixture@example.test")
        git(self.source, "commit", "--allow-empty", "-qm", "Base")
        (self.source / "change").touch()
        git(self.source, "add", "change")
        git(self.source, "commit", "-qm", "Change")
        self.base, self.head = git(
            self.source, "rev-parse", "HEAD^", "HEAD"
        ).splitlines()
        git(self.source, "replace", self.head, self.base)
        await self.prepare()
        self.assertTrue((self.dest / "change").exists())

    async def test_full_distinct_commit_ids_and_ancestry_before_authorization(self):
        tree = git(self.source, "rev-parse", "HEAD^{tree}")
        other = git(self.source, "commit-tree", tree, "-m", "Unrelated")
        git(self.source, "tag", "-a", "annotated", "-m", "Tag")
        for fields in (
            {"base": self.base[:10]},
            {"base": other},
            {"base": tree},
            {"head": self.base},
            {"head": "HEAD"},
            {"head": tree},
            {"head": git(self.source, "rev-parse", "annotated")},
            {"head": "0" * 40},
        ):
            with self.subTest(fields=fields), self.error("review_range"):
                await self.prepare(**fields)
        self.authorize.assert_not_called()
        self.assertFalse(self.dest.exists())

    async def test_strict_destination_and_no_adoption_even_of_empty_directories(self):
        for path in (
            self.root / "other-check-123456abcde0",
            self.source / "check-123456abcde0",
            str(self.dest)[:-1],
            str(self.dest) + "0",
            str(self.dest)[:-1] + "F",
        ):
            with self.error("review_worktree"):
                await self.prepare(cwd=path)
        self.dest.symlink_to(self.root / "missing")
        with self.error("review_exists"):
            await self.prepare()
        self.assertTrue(self.dest.is_symlink())
        self.dest.unlink()
        self.dest.mkdir()
        with self.error("review_exists"):
            await self.prepare()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.authorize.assert_not_called()
        self.dest.rmdir()
        self.authorize.side_effect = self.dest.mkdir
        with self.error("review_exists"):
            await self.prepare()
        self.assertEqual(list(self.dest.iterdir()), [])

    async def test_authorization_and_git_capability_precede_side_effects(self):
        for result, reason in (
            ((129, b""), "review_git"),
            ((None, b""), "review_unavailable"),
        ):
            with patch("git_review.run_git", return_value=result), self.error(reason):
                await self.prepare()
        self.authorize.assert_not_called()
        self.authorize.return_value = False
        with self.assertRaises(web.HTTPForbidden):
            await self.prepare()
        self.assertFalse(self.dest.exists())
        for refusal in (web.HTTPUnauthorized, web.HTTPConflict):
            self.authorize.side_effect = refusal
            with self.assertRaises(refusal):
                await self.prepare()
            self.assertFalse(self.dest.exists())

    async def test_recheck_head_after_status(self):
        git(self.source, "worktree", "add", "-q", "--detach", self.dest, self.head)
        run = git_review.run_git

        async def advance(*args, **kwargs):
            result = await run(*args, **kwargs)
            if "status" in args:
                git(self.dest, "commit", "--allow-empty", "-qm", "Moved")
            return result

        with patch("git_review.run_git", advance), self.error("review_range"):
            await self.check(self.dest)

    async def test_directory_replaced_during_status(self):
        run = git_review.run_git

        async def replace(*args, **kwargs):
            result = await run(*args, **kwargs)
            if "status" in args:
                self.source.rename(self.root / "previous")
                self.source.mkdir()
            return result

        with patch("git_review.run_git", replace), self.error("review_worktree"):
            await self.check(self.source)

    async def test_partial_creation_is_left_for_inspection(self):
        run = git_review.run_git

        async def interrupt(*args, **kwargs):
            if "add" in args:
                (self.dest / "partial").touch()
                return None, b""
            return await run(*args, **kwargs)

        with patch("git_review.run_git", interrupt), self.error("review_uncertain"):
            await self.prepare()
        with self.error("review_exists"):
            await self.prepare()
        self.assertTrue((self.dest / "partial").exists())
        self.authorize.assert_called_once_with()

    async def test_recheck_new_tree_after_successful_creation(self):
        run = git_review.run_git

        async def dirty(*args, **kwargs):
            result = await run(*args, **kwargs)
            if "add" in args:
                (self.dest / "untracked").touch()
            return result

        with patch("git_review.run_git", dirty), self.error("review_dirty"):
            await self.prepare()
        self.assertTrue((self.dest / "untracked").exists())
