"""A task can revisit a diff after the branch advances."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import git_review
from machines import Machines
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
        registry = Machines({}, root / "machines.json")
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
