"""Fixed-range reviews on disposable Git worktrees and offline ACP programs."""

import asyncio
import os
import uuid
from unittest.mock import patch

from aiohttp import web

import git_review
import worktrees
from ade.acp import Client
from tests.git_fixture import git, repository
from tests.test_acp import AgentFixture


class FixedReviews(AgentFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(
            patch.dict(
                os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull
            )
        )
        self.source = self.directory / "Author"
        self.worker = self.directory / "Review tree"
        repository(self.source)
        self.base = git(self.source, "rev-parse", "HEAD")
        git(self.source, "commit", "-qam", "Change")
        self.head = git(self.source, "rev-parse", "HEAD")
        self.checkout(self.worker)
        self.lead, self.target = await asyncio.gather(
            self.agent(self.source), self.agent(self.worker)
        )
        self.question = {
            "id": self.lead,
            "turn": 0,
            "target": self.target,
            "target_turn": 0,
            "text": "检查并发与回归。\n  check whitespace  ",
            "base": self.base,
        }

    def checkout(self, path):
        git(self.source, "worktree", "add", "-q", "--detach", path, self.head)

    async def test_replaced_reviewer_at_identical_head_cannot_receive_a_turn(self):
        request = await self.confirm()
        old = self.directory / "old"
        git(self.source, "worktree", "move", self.worker, old)
        self.checkout(self.worker)
        (old / "app.py").write_text("value = 99\n")
        # The original ACP process still lives in old. Checking Git at the
        # displayed path alone sees a clean checkout at the expected HEAD.
        self.assertEqual(git(self.worker, "status", "--porcelain"), "")
        self.assertEqual(git(self.worker, "rev-parse", "HEAD"), request["head"])
        self.assertEqual(
            await self.post("request_review", 409, **request), "cwd_changed"
        )
        self.assertEqual(
            await self.post("prompt", 409, id=self.target, turn=0, text="check"),
            "cwd_changed",
        )
        for actor in (self.target, self.lead):
            self.assertEqual((await self.wait(actor, "idle", 0))["messages"], [])
        fresh = await self.agent(self.worker)
        await self.post("prompt", id=fresh, turn=0, text="new checkout")
        await self.wait(fresh, "idle", 1)

    async def test_old_git_reports_missing_capability_before_worktree_validation(self):
        with patch("git_review.run_git", return_value=(129, b"")) as run:
            result = await self.post("preview_review", 409, **self.question)
            self.assertEqual(result, "review_git")
            run.assert_awaited_once()
            self.assertIn("--attr-source=HEAD", run.await_args.args)

    async def test_moving_a_worker_keeps_rejection_but_blocks_approval_and_report(self):
        await self.post(
            "request_report",
            id=self.lead,
            turn=0,
            target=self.target,
            target_turn=0,
            text="permission",
        )
        pending = await self.wait(self.target, "waiting")
        reply = {"id": self.target, "permission": pending["permissions"][0]["id"]}
        git(self.source, "worktree", "move", self.worker, self.directory / "other")
        self.assertEqual(
            await self.post("reply", 409, option="yes", **reply), "cwd_changed"
        )
        self.assertEqual(pending, await self.wait(self.target, "waiting"))
        await self.post("reply", option="no", **reply)
        await self.wait(self.target, "idle", 1)
        author = await self.wait(self.lead, "idle", 0)
        self.assertEqual(author["messages"][-1]["kind"], "report_issue")
        self.assertEqual(author["messages"][-1]["reason"], "cwd_changed")
        self.assertEqual(author["reports"], 0)
        await self.post("end", id=self.target, turn=1)

    async def test_changed_author_cannot_consume_a_summary_or_delegate(self):
        await self.post("request_review", **await self.confirm())
        await self.wait(self.target, "idle", 1)
        before = await self.wait(self.lead, "idle", 0)
        report = before["messages"][-1]["id"]
        moved = self.directory / "moved"
        self.source.rename(moved)
        # Even a replacement with a valid checkout and matching commit
        # does not belong to the live ACP process.
        git(moved, "clone", "-q", moved, self.source)
        self.assertEqual(git(self.source, "rev-parse", "HEAD"), self.head)
        self.assertEqual(
            await self.post("review_changes", 409, id=self.lead, turn=0, report=report),
            "cwd_changed",
        )
        self.assertEqual(
            await self.post("summarize", 409, id=self.lead, turn=0, report=report),
            "cwd_changed",
        )
        for action in ("delegate", "prompt", "request_report"):
            self.assertEqual(
                await self.post(
                    action,
                    409,
                    id=self.lead,
                    turn=0,
                    target=self.target,
                    target_turn=1,
                    text="inspect",
                ),
                "cwd_changed",
            )
        self.assertEqual(before, await self.wait(self.lead, "idle", 0))
        self.source.rename(self.directory / "replacement")
        moved.rename(self.source)
        await self.post("summarize", id=self.lead, turn=0, report=report)
        await self.wait(self.lead, "idle", 1)

    async def agent(self, path):
        key = await self.post("create", profile="Echo", cwd=str(path), name=path.name)
        await self.wait(key, "idle", 0)
        return key

    async def send(self, action, data):
        payload = {"key": uuid.uuid4().hex, "action": action, **data}
        async with self.client.post("/v1/agents", json=payload) as response:
            self.assertEqual(response.status, 200, await response.text())
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return await response.json()

    async def confirm(self, **changes):
        data = self.question | changes
        result = await self.send("preview_review", data)
        return data | {"head": result["review"]["head"], "preview": result["preview"]}

    async def reviewed(self):
        await self.post("request_review", **await self.confirm())
        await self.wait(self.target, "idle", 1)
        lead = await self.wait(self.lead, "idle", 0)
        return lead["messages"][-1]["id"]

    def advance(self, title):
        (self.source / "app.py").write_text(title + "\n")
        git(self.source, "commit", "-qam", title)
        head = git(self.source, "rev-parse", "HEAD")
        git(self.worker, "checkout", "-q", head)
        return head

    async def test_review_changes_reads_summarized_report_without_writing(self):
        report = await self.reviewed()
        await self.post("summarize", id=self.lead, turn=0, report=report)
        await self.wait(self.lead, "idle", 1)
        before = await self.state(self.lead)
        self.assertTrue(before["capabilities"]["review_followup"])
        receipts = self.store.actions.copy()
        read = {"key": uuid.uuid4().hex, "id": self.lead, "report": report, "turn": 1}
        args = dict(self.question, turn=1, target_turn=1, followup=report)
        scope = {
            "source": str(self.source),
            "start": self.base,
            "previous": self.head,
            "head": self.head,
            "incremental": False,
            "full": False,
            "dirty": False,
        }
        self.assertEqual(
            await self.send("review_changes", read),
            {"id": self.lead, "report": report, "followup": scope},
        )
        self.assertEqual(
            await self.post("preview_review", 409, head=self.head, **args),
            "review_range",
        )
        head = self.advance("Fix")
        (self.source / "new").touch()
        scope.update(head=head, incremental=True, full=True, dirty=True)
        self.assertEqual((await self.send("review_changes", read))["followup"], scope)
        self.assertEqual(
            await self.post("preview_review", 409, head=head, **args),
            "review_dirty",
        )
        self.assertEqual(await self.state(self.lead), before)
        self.assertEqual(self.store.actions, receipts)

    async def test_followup_retains_first_base_and_pins_receipt_to_report(self):
        report = await self.reviewed()
        head = self.advance("Fix")
        args = dict(
            self.question, target_turn=1, text="Check fixes", base=self.head, head=head
        )
        prior = {"report": report, "start": self.base, "previous": self.head}
        ordinary = await self.send("preview_review", args)
        args["followup"] = report
        preview = await self.send("preview_review", args)
        self.assertEqual(preview["review"]["followup"], prior)
        self.assertEqual(preview["prompt"], ordinary["prompt"])
        self.assertNotIn(self.question["text"], preview["prompt"])
        self.assertNotEqual(preview["preview"], ordinary["preview"])
        self.assertEqual(
            await self.post("request_review", 409, preview=ordinary["preview"], **args),
            "stale",
        )
        data = dict(args, key=uuid.uuid4().hex, preview=preview["preview"])
        receipt = await self.send("request_review", data)
        self.assertEqual(receipt["review"], preview["review"])
        await self.wait(self.target, "idle", 2)
        after = await self.wait(self.lead, "idle", 0)
        latest = after["messages"][-1]
        self.assertEqual(latest["review"]["followup"], prior)
        self.assertNotIn("followup", after["messages"][1]["review"])
        next_head = self.advance("Second fix")
        again = await self.send(
            "review_changes", {"id": self.lead, "turn": 0, "report": latest["id"]}
        )
        self.assertEqual(again["followup"]["start"], self.base)
        self.assertEqual(again["followup"]["previous"], head)
        full = dict(args, target_turn=2, followup=latest["id"], head=next_head)
        # H is a real ancestor but neither the initial base nor the latest report's head.
        self.assertEqual(await self.post("preview_review", 409, **full), "review_range")
        full["base"] = self.base
        confirmed = await self.confirm(**full)
        self.advance("Race")
        self.assertEqual(
            await self.post("request_review", 409, **confirmed), "review_range"
        )
        with (
            patch("git_review.run_git") as check,
            patch.object(Client, "prompt") as send,
        ):
            self.assertEqual(await self.send("lookup_review", data), receipt)
            self.assertEqual(await self.send("request_review", data), receipt)
            self.assertEqual(
                await self.post(
                    "lookup_review", 409, **dict(data, followup=latest["id"])
                ),
                "unknown_review",
            )
            check.assert_not_called()
            send.assert_not_called()
        self.assertEqual(await self.wait(self.lead, "idle", 0), after)

    async def test_rewritten_head_allows_only_reachable_ranges(self):
        report = await self.reviewed()
        read = {"id": self.lead, "turn": 0, "report": report}
        git(self.source, "commit", "--amend", "-qm", "Replacement")
        head = git(self.source, "rev-parse", "HEAD")
        git(self.worker, "checkout", "-q", head)
        scope = (await self.send("review_changes", read))["followup"]
        self.assertFalse(scope["incremental"])
        self.assertTrue(scope["full"])
        args = dict(self.question, target_turn=1, head=head, followup=report)
        self.assertEqual(
            await self.post("preview_review", 409, **dict(args, base=self.head)),
            "review_range",
        )
        full = await self.confirm(**args)
        # A missing previous object does not invalidate the first base.
        missing = await worktrees.review_changes(str(self.source), self.base, "0" * 40)
        self.assertEqual(missing, dict(scope, previous="0" * 40))
        await self.post("request_review", **full)
        await self.wait(self.target, "idle", 2)
        tree = git(self.source, "rev-parse", "HEAD^{tree}")
        orphan = git(self.source, "commit-tree", tree, "-m", "Unrelated")
        git(self.source, "checkout", "-q", orphan)
        scope = (await self.send("review_changes", read))["followup"]
        self.assertFalse(scope["full"] or scope["incremental"])

    async def test_followup_rejects_forged_or_foreign_report_metadata(self):
        report = await self.reviewed()
        read = {"id": self.lead, "turn": 0, "report": report}
        request = dict(self.question, target_turn=1, followup=report)
        with patch("git_review.run_git") as check:
            for fields in (
                {"source": str(self.worker)},
                {"head": self.head},
                {"report": {"start": self.base}},
                {"turn": False},
            ):
                await self.post("review_changes", 400, **(read | fields))
            self.assertEqual(
                await self.post(
                    "review_changes", 409, id=self.target, turn=1, report=report
                ),
                "stale",
            )
            await self.post("preview_review", 400, **request)
            for fields in (
                {"start": self.base},
                {"previous": self.head},
                {"followup": read},
            ):
                await self.post(
                    "preview_review", 400, head=self.head, **(request | fields)
                )
            self.assertEqual(
                await self.post(
                    "preview_review",
                    409,
                    head=self.head,
                    **dict(request, followup="a" * 32),
                ),
                "stale",
            )
            check.assert_not_called()
        await self.post("end", id=self.lead, turn=0)
        self.assertEqual(await self.post("review_changes", 409, **read), "stale")

    async def test_review_changes_rechecks_head_turn_and_authorization(self):
        report = await self.reviewed()
        read = {"id": self.lead, "turn": 0, "report": report}
        run = git_review.run_git

        async def advance(*args, **kwargs):
            result = await run(*args, **kwargs)
            if "status" in args:
                git(self.source, "commit", "--allow-empty", "-qm", "Advance")
            return result

        with patch.object(git_review, "run_git", advance):
            self.assertEqual(
                await self.post("review_changes", 409, **read), "review_range"
            )
        with patch(
            "files.require_authorized", side_effect=[None, web.HTTPUnauthorized()]
        ):
            async with self.client.post(
                "/v1/agents",
                json=dict(read, action="review_changes", key=uuid.uuid4().hex),
            ) as response:
                self.assertEqual(response.status, 401)
        inspect = worktrees.review_changes

        async def prompt(*args):
            result = await inspect(*args)
            await self.post("prompt", id=self.lead, turn=0, text="New turn")
            return result

        with patch.object(worktrees, "review_changes", prompt):
            self.assertEqual(await self.post("review_changes", 409, **read), "stale")
        await self.wait(self.lead, "idle", 1)

    async def test_preview_exact_prompt_and_manual_report_with_pinned_range(self):
        before = await self.state()
        self.assertTrue(before["capabilities"]["fixed_review"])
        review = {
            "base": self.base,
            "head": self.head,
            "source": str(self.source),
            "worker": str(self.worker),
        }
        preview = await self.send("preview_review", self.question)
        self.assertEqual(preview["review"], review)
        self.assertEqual(preview["id"], self.lead)
        prompt = preview["prompt"]
        self.assertTrue(prompt.endswith(self.question["text"]))
        for oid in (self.base, self.head):
            self.assertIn(oid, prompt)
        self.assertNotIn(str(self.directory), prompt)
        self.assertRegex(preview["preview"], "^[a-f0-9]{64}$")
        data = await self.confirm(head=self.head)
        self.assertEqual(data["preview"], preview["preview"])
        self.assertEqual(before, await self.state())
        self.assertEqual((await self.send("request_review", data))["review"], review)
        worker = await self.wait(self.target, "idle", 1)
        self.assertIsNone(worker["grant_to"])
        self.assertEqual(worker["messages"][0]["review"], review)
        lead = await self.wait(self.lead, "idle", 0)
        request, report = lead["messages"]
        self.assertEqual(request["text"], prompt)
        self.assertEqual(request["review"], review)
        self.assertEqual(report["review"], review)
        self.assertEqual(report["status"], "received")
        self.assertEqual(report["detail"], prompt)
        self.assertEqual(report["text"], "Echo: " + prompt)
        git(self.worker, "checkout", "-q", self.base)
        await self.post("summarize", id=self.lead, turn=0, report=report["id"])
        after = await self.wait(self.lead, "idle", 1)
        self.assertEqual(after["messages"][1]["review"], review)
        self.assertIn(self.head, after["messages"][-1]["text"])

    async def test_three_parallel_confirmations_and_duplicate_receipt(self):
        requests = [await self.confirm()]
        for name in ("second", "third"):
            path = self.directory / name
            self.checkout(path)
            requests.append(
                await self.confirm(target=await self.agent(path), head=self.head)
            )
        same_checkout = await self.agent(self.worker)
        extra = await self.confirm(target=same_checkout)
        first = requests[0]
        first["key"] = uuid.uuid4().hex
        # Hold all three clients at the write boundary until overlap is proven.
        prompt = Client.prompt
        with patch.object(Client, "prompt", autospec=True) as submit:
            *sent, again = await asyncio.gather(
                *(self.send("request_review", data) for data in [*requests, first])
            )
            self.assertEqual(sent[0], again)
            self.assertEqual(submit.call_count, 3)
            self.assertEqual(
                (await self.wait(self.lead, "idle", 0))["manual_pending"], 3
            )
            self.assertEqual(await self.post("request_review", 409, **extra), "busy")
            attempts = submit.call_args_list
        for attempt in attempts:
            client, blocks = attempt.args
            self.assertEqual(len(blocks), 1)
            prompt(client, blocks)
        for data in requests:
            await self.wait(data["target"], "idle", 1)
        self.assertEqual((await self.wait(self.lead, "idle", 0))["reports"], 3)
        (self.worker / "new").touch()
        self.assertEqual(await self.send("request_review", first), again)
        self.assertEqual(
            await self.post(
                "request_review", 409, **(first | {"target": same_checkout})
            ),
            "stale",
        )

    async def test_lookup_review_only_reads_an_exact_dispatch_receipt(self):
        self.assertTrue((await self.state())["capabilities"]["review_receipts"])
        data = await self.confirm() | {"key": uuid.uuid4().hex}
        # A lookup that races ahead of dispatch must not reserve the key.
        with (
            patch("git_review.run_git") as check,
            patch.object(Client, "prompt") as send,
        ):
            self.assertEqual(
                await self.post("lookup_review", 409, **data), "unknown_review"
            )
            check.assert_not_called()
            send.assert_not_called()
        receipt = await self.send("request_review", data)
        await self.wait(self.target, "idle", 1)
        await self.post("end", id=self.target, turn=1)
        await self.post("remove", id=self.target, turn=1)
        git(self.worker, "checkout", "-q", self.base)
        before = await self.state(self.lead)
        with (
            patch("git_review.run_git") as check,
            patch.object(Client, "prompt") as send,
        ):
            for mismatch in (
                {"key": uuid.uuid4().hex},
                {"id": self.target},
                {"target": self.lead},
                {"turn": 1},
                {"target_turn": 1},
                {"text": data["text"].strip()},
                {"base": self.head},
                {"head": self.base},
                {"preview": ""},
                {"extra": True},
            ):
                self.assertEqual(
                    await self.post("lookup_review", 409, **(data | mismatch)),
                    "unknown_review",
                )
            self.assertEqual(await self.send("lookup_review", data), receipt)
            self.assertEqual(await self.send("lookup_review", data), receipt)
            self.assertEqual(await self.state(self.lead), before)
            check.assert_not_called()
            send.assert_not_called()

    async def test_changed_inputs_and_worktrees_cannot_be_sent(self):
        data = await self.confirm()
        for change in (
            {"text": "changed"},
            {"preview": ""},
            {"target": await self.agent(self.worker)},
        ):
            self.assertEqual(
                await self.post("request_review", 409, **(data | change)), "stale"
            )
        for cwd in (self.source, self.worker):
            git(cwd, "config", "status.showUntrackedFiles", "no")
            file = cwd / "untracked"
            file.touch()
            self.assertEqual(
                await self.post("request_review", 409, **data), "review_dirty"
            )
            file.unlink()
            (cwd / "app.py").write_text("edited\n")
            self.assertEqual(
                await self.post("preview_review", 409, **self.question), "review_dirty"
            )
            git(cwd, "restore", "app.py")
        git(self.worker, "checkout", "-q", self.base)
        self.assertEqual(await self.post("request_review", 409, **data), "review_range")
        git(self.source, "commit", "-qm", "Another change", "--allow-empty")
        git(self.worker, "checkout", "-q", git(self.source, "rev-parse", "HEAD"))
        self.assertEqual(await self.post("request_review", 409, **data), "review_range")
        self.assertEqual((await self.wait(self.target, "idle", 0))["messages"], [])

    async def test_requires_registered_distinct_roots_and_a_strict_ancestor(self):
        nested = self.worker / "nested"
        nested.mkdir()
        clone = self.directory / "clone"
        git(self.source, "clone", "-q", self.source, clone)
        copy = self.directory / "copy"
        copy.mkdir()
        for filename in (".git", "app.py"):
            (copy / filename).write_bytes((self.worker / filename).read_bytes())
        for path in (self.source, nested, clone, copy):
            data = self.question | {"target": await self.agent(path)}
            self.assertEqual(
                await self.post("preview_review", 409, **data), "review_worktree"
            )
        tree = git(self.source, "rev-parse", "HEAD^{tree}")
        unrelated = git(self.source, "commit-tree", tree, "-m", "Unrelated")
        git(self.source, "tag", "-a", "tagged", "-m", "Tag", self.base)
        tag = git(self.source, "rev-parse", "tagged")
        for base in (self.head, tree, unrelated, tag, "HEAD~1", self.base[:10]):
            data = self.question | {"base": base}
            self.assertEqual(
                await self.post("preview_review", 409, **data), "review_range"
            )

    async def test_head_advances_during_dispatch_checks(self):
        data = await self.confirm()
        run = git_review.run_git

        async def advance(*args, **kwargs):
            result = await run(*args, **kwargs)
            if "status" in args and str(self.worker) in args:
                git(self.source, "commit", "-qm", "Move HEAD", "--allow-empty")
            return result

        with patch.object(git_review, "run_git", advance):
            self.assertEqual(
                await self.post("request_review", 409, **data), "review_range"
            )
        self.assertNotEqual(git(self.source, "rev-parse", "HEAD"), self.head)
        self.assertEqual((await self.wait(self.target, "idle", 0))["messages"], [])

    async def test_recheck_turns_after_git_and_never_use_git_for_ordinary_reports(self):
        data = await self.confirm()
        validate = worktrees.review_range
        for agent, turn in ((self.lead, "turn"), (self.target, "target_turn")):

            async def concurrent_turn(*args, agent=agent):
                result = await validate(*args)
                await self.post("prompt", id=agent, turn=0, text="new turn")
                await self.wait(agent, "idle", 1)
                return result

            with patch.object(worktrees, "review_range", concurrent_turn):
                self.assertEqual(
                    await self.post("request_review", 409, **data), "stale"
                )
            self.question[turn] = 1
            data = await self.confirm()
        with patch("git_review.run_git", return_value=(None, b"")) as git_call:
            self.assertEqual(
                await self.post("request_review", 409, **data), "review_unavailable"
            )
            git_call.reset_mock()
            ordinary = {**self.question}
            del ordinary["base"]
            await self.post("request_report", **ordinary)
            await self.wait(self.target, "idle", 2)
            git_call.assert_not_called()
        report = (await self.wait(self.lead, "idle", 1))["messages"][-1]
        self.assertNotIn("review", report)
        self.assertEqual(
            await self.post(
                "review_changes", 409, id=self.lead, turn=1, report=report["id"]
            ),
            "stale",
        )

    async def test_payload_size_and_explicit_confirmation(self):
        large = self.question | {"text": "测" * 10920}
        self.assertEqual(
            await self.post("preview_review", 400, **large), "review_too_large"
        )
        data = await self.confirm()
        for field in ("head", "preview"):
            partial = data.copy()
            del partial[field]
            self.assertEqual(
                await self.post("request_review", 400, **partial), "bad_request"
            )
        self.assertEqual(
            await self.post("request_review", 400, **data, grant=True), "bad_request"
        )
        self.assertEqual((await self.wait(self.target, "idle", 0))["messages"], [])

    async def test_oversized_answer_keeps_the_original_range_without_partial_text(self):
        # A valid request can still yield a longer answer. Echo adds six bytes.
        probe = await self.send("preview_review", self.question | {"text": "x"})
        data = await self.confirm(text="x" * (32769 - len(probe["prompt"].encode())))
        await self.send("request_review", data)
        worker = await self.wait(self.target, "idle", 1)
        self.assertGreater(len(worker["messages"][-1]["text"]), 32768)
        lead = await self.wait(self.lead, "idle", 0)
        self.assertEqual((lead["reports"], lead["review_issues"]), (0, 1))
        request, issue = lead["messages"]
        self.assertEqual(request["status"], "failed")
        self.assertEqual((issue["kind"], issue["reason"]), ("report_issue", "too_long"))
        self.assertEqual(issue["review"], probe["review"])
        self.assertEqual(issue["detail"], request["text"])
        self.assertEqual(issue["text"], "")
        self.assertEqual(
            await self.post(
                "review_changes", 409, id=self.lead, turn=0, report=issue["id"]
            ),
            "stale",
        )
