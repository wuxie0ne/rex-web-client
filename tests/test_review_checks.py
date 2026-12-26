"""Exercise reviewed revisions through a real gateway, disposable core and Echo."""

import asyncio
import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

from tests.ade_fixture import host_at, studio_config
from tests.git_fixture import git, repository
from tests.hc_fixture import isolated_hc
from tests.host_client import HostClient, HostError
from tests.task_fixture import task, task_socket
from tests.web_client import signed_in_client


class ReviewChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.enterContext(
            patch.dict(
                os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull
            )
        )
        hc = await self.enterAsyncContext(isolated_hc())
        sock = await self.enterAsyncContext(host_at(self.root, hc))
        self.host = HostClient(sock)
        self.remote = AsyncMock(wraps=self.host)
        listener = await task_socket(self, self.root, self.remote)
        self.client, self.headers = await signed_in_client(
            self, self.root, studio_config(listener)
        )
        self.repo = self.root / "work tree"
        self.peer = self.root / "peer"
        repository(self.repo)
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "commit", "-qam", "Review")
        self.head = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "worktree", "add", "-q", "--detach", self.peer, self.head)
        self.lead, self.worker = await asyncio.gather(
            self.agent(self.repo), self.agent(self.peer)
        )
        self.source = {
            "host": "studio",
            "session_id": "agent:" + self.lead,
            "block_id": self.lead,
            "label": "Author",
        }
        data = task(targets=[self.source])
        async with self.client.post(
            "/api/tasks", headers=self.headers, json=data
        ) as res:
            self.assertEqual(res.status, 200)
        self.path = "/api/tasks/" + data["id"] + "/checks"
        self.report = await self.request_report()

    async def acp(self, action, **fields):
        return await self.host.request(
            "agents", {"action": action, "key": uuid.uuid4().hex, **fields}
        )

    async def idle(self, aid, turn):
        async with asyncio.timeout(5):
            query = {"id": aid}
            while True:
                state = await self.host.request("agents", **query)
                agent = next(a for a in state["agents"] if a["id"] == aid)
                if agent["state"] == "idle" and agent["turn"] == turn:
                    return state["detail"]["messages"]
                query["since"] = state["revision"]

    async def agent(self, cwd):
        aid = (await self.acp("create", profile="Echo", cwd=str(cwd)))["id"]
        await self.idle(aid, 0)
        return aid

    async def request_report(self, turn=0):
        args = {
            "id": self.lead,
            "turn": 0,
            "target": self.worker,
            "target_turn": turn,
            "text": "Check the new default",
            "base": self.base,
        }
        preview = await self.acp("preview_review", **args)
        await self.acp(
            "request_review", **args, head=self.head, preview=preview["preview"]
        )
        await self.idle(self.worker, turn + 1)
        return (await self.idle(self.lead, 0))[-1]["id"]

    def command(self, *, create=False, **changes):
        run = uuid.uuid4()
        return {
            "action": "run_review",
            "id": str(run),
            "version": 1,
            "source": self.source,
            "name": "Default",
            "command": "grep -qx 'value = 2' app.py && exit 17",
            "remember": False,
            "cwd": str(self.repo) + ("-check-" + run.hex[:12] if create else ""),
            "review": {
                "turn": 0,
                "reports": [self.report],
                "source": str(self.repo),
                "base": self.base,
                "head": self.head,
                "create": create,
            },
            **changes,
        }

    async def send(self, body, status=200):
        async with self.client.post(self.path, json=body, headers=self.headers) as res:
            self.assertEqual(res.status, status, await res.text())
            return await res.json() if status == 200 else None

    async def snapshot(self):
        async with self.client.get("/api/tasks", headers=self.headers) as res:
            self.assertEqual(res.status, 200)
            return await res.json()

    async def result(self, run):
        async with asyncio.timeout(5):
            while run["state"] == "running":
                async with self.client.get(
                    "/api/studio/overview", headers=self.headers
                ) as res:
                    self.assertEqual(res.status, 200)
                run = (await self.snapshot())["checks"][run["id"]]
                await asyncio.sleep(0.02)
        return run

    def summary(self, run, **kwargs):
        return {
            "action": "summarize_checked",
            "key": uuid.uuid4().hex,
            "id": self.lead,
            "reports": [self.report],
            "turn": 0,
            "check": run["id"],
            "note": "",
            **kwargs,
        }

    async def submit(self, body, status=200):
        async with self.client.post(
            "/api/ade/studio/agents", headers=self.headers, json=body
        ) as res:
            self.assertEqual(res.status, status, await res.text())
            if status == 200:
                return await res.json()

    async def test_summary_pins_one_run_and_one_turn_after_output_was_closed(self):
        second = await self.request_report(1)
        data = self.command(remember=True)
        run = await self.result(await self.send(data))
        await self.send({"action": "close", "id": run["id"]})
        newer = await self.result(await self.send(self.command(command="exit 0")))
        self.assertEqual(newer["state"], "passed")
        body = self.summary(
            run, reports=[self.report, second], note="Selected by hand."
        )
        first = await self.submit(body)
        self.assertEqual(first["id"], self.lead)
        self.assertEqual(first, await self.submit({**body, "action": "lookup_summary"}))
        await self.submit(
            {**body, "action": "lookup_summary", "check": newer["id"]}, 409
        )
        self.assertEqual(first, await self.submit(body))
        rows = await self.idle(self.lead, 1)
        output = next(row["text"] for row in rows if row["kind"] == "agent")
        sources = json.loads(output.split("\n", 1)[1])
        self.assertEqual(len(sources["reports"]), 2)
        self.assertEqual(sources["check"]["exit_code"], 17)
        self.assertEqual(sources["check"]["id"], run["id"])
        self.assertEqual(sources["check"]["head"], self.head)
        self.assertEqual(sources["user_note"], body["note"])
        self.assertNotIn(data["command"], output)
        self.assertNotIn(newer["id"], output)
        await self.submit(self.summary(run), 409)

    async def test_wrong_source_ordinary_runs_and_forged_results_never_reach_lead(self):
        plain = self.command(action="run", command="exit 0")
        plain.pop("review")
        ordinary = await self.result(await self.send(plain))
        await self.submit(self.summary(ordinary), 409)
        run = await self.result(await self.send(self.command()))
        body = self.summary(run)
        await self.submit({**body, "id": self.worker}, 409)
        await self.submit({**body, "exit_code": 0}, 400)
        await self.submit({**body, "note": "x" * 2001}, 400)
        evidence = {k: run[k] for k in ("id", "name", "cwd", "started", "exit_code")}
        evidence.update({k: run["review"][k] for k in ("source", "base", "head")})
        fake = {**body, "check": {**evidence, "exit_code": 0}}
        await self.submit(fake, 400)
        with self.assertRaises(HostError) as error:
            await self.host.request("agents", fake)
        self.assertEqual(error.exception.status, 400)
        self.assertEqual((await self.idle(self.lead, 0))[-1]["status"], "received")

    async def test_new_revision_cannot_use_an_earlier_check(self):
        run = await self.result(await self.send(self.command()))
        (self.repo / "app.py").write_text("value = 3\n")
        git(self.repo, "commit", "-qam", "Another change")
        self.head = git(self.repo, "rev-parse", "HEAD")
        git(self.peer, "checkout", "-q", "--detach", self.head)
        other = await self.request_report(1)
        for reports in ([other], [self.report, other]):
            await self.submit(self.summary(run, reports=reports), 409)
        self.assertEqual((await self.idle(self.lead, 0))[-1]["status"], "received")
        await self.submit(self.summary(run))
        await self.idle(self.lead, 1)

    async def test_inspection_has_no_effect_and_does_not_authorize_a_later_run(self):
        body = self.command()
        probe = {k: body[k] for k in ("id", "version", "source", "review", "cwd")}
        probe["action"] = "inspect_review"
        await self.send({**probe, "command": "false"}, 400)
        self.assertEqual(
            await self.send(probe),
            {"run": body["id"], "head": self.head, "cwd": str(self.repo)},
        )
        (self.repo / "extra").touch()
        self.assertEqual(await self.send(probe), {"reason": "review_dirty"})
        self.assertFalse((await self.snapshot())["checks"])
        run = await self.send(body)
        self.assertEqual(run["state"], "skipped")
        self.assertEqual(run["reason"], "review_dirty")
        self.assertFalse((await self.host.request("terminals"))["terminals"])

    async def test_read_record_after_consuming_reports_and_closing_output(self):
        data = self.command(create=True, remember=True)
        run = await self.result(await self.send(data))
        await self.submit(self.summary(run))
        await self.idle(self.lead, 1)
        await self.send({"id": run["id"], "action": "close"})
        query = {"id": run["id"], "action": "inspect_record"}
        before = await self.snapshot()
        requests = []

        async def observe(path, body):
            self.assertEqual(path, "review-checks")
            requests.append(body)
            return await self.host.request(path, body)

        with patch.object(self.remote, "request", observe):
            await self.send({**query, "cwd": str(self.peer)}, 400)
            await self.send({**query, "id": str(uuid.uuid4())}, 404)
            self.assertEqual(
                await self.send(query),
                {
                    "run": run["id"],
                    "source": "ready",
                    "checkout": "ready",
                    "head": self.head,
                },
            )
            (Path(run["cwd"]) / "app.py").write_text("value = 9\n")
            self.assertEqual((await self.send(query))["checkout"], "review_dirty")
        self.assertEqual([row["action"] for row in requests], ["inspect_record"] * 2)
        self.assertNotIn(data["command"], json.dumps(requests))
        with self.assertRaises(HostError) as exc:
            await self.host.request("review-checks", {**requests[0], "argv": ["true"]})
        self.assertEqual(exc.exception.status, 400)
        self.assertEqual(await self.snapshot(), before)
        self.assertFalse((await self.host.request("terminals"))["terminals"])

    async def test_history_cannot_substitute_paths_or_persist_a_stale_observation(self):
        run = await self.result(await self.send(self.command()))
        query = {"id": run["id"], "action": "inspect_record"}
        good = {
            "run": run["id"],
            "source": "ready",
            "checkout": "ready",
            "head": self.head,
        }
        for bad in (
            {"run": "other"},
            {"checkout": str(self.peer)},
            {"head": self.base},
            {"cwd": str(self.peer)},
        ):
            with patch.object(self.remote, "request", return_value={**good, **bad}):
                self.assertEqual(
                    await self.send(query), {"reason": "review_unavailable"}
                )
        with patch.object(
            self.remote, "request", side_effect=HostError(400, "Bad Request")
        ):
            self.assertEqual(await self.send(query), {"reason": "review_unsupported"})

        async def late(*args):
            await self.send({**query, "action": "acknowledge"})
            return good

        with patch.object(self.remote, "request", late):
            await self.send(query, 409)

    async def test_recreated_author_path_cannot_authorize_a_command(self):
        body = self.command(create=True)
        self.repo.rename(self.root / "elsewhere")
        self.repo.mkdir()
        result = await self.send(body)
        self.assertEqual(result["state"], "skipped")
        self.assertEqual(result["reason"], "review_missing")
        self.assertFalse(Path(body["cwd"]).exists())

    async def test_new_tree_checks_original_commit_after_author_advances(self):
        git(self.repo, "worktree", "remove", self.peer)
        app = self.repo / "app.py"
        app.write_text("value = 3\n")
        git(self.repo, "commit", "-qam", "Later")
        app.write_text("value = 4\n")
        refused = await self.send(self.command())
        self.assertEqual(
            (refused["state"], refused["reason"]), ("skipped", "review_range")
        )
        data = self.command(create=True)
        run = await self.result(await self.send(data))
        self.assertEqual((run["state"], run["exit_code"]), ("failed", 17))
        self.assertEqual(run["review"], data["review"])
        self.assertNotIn(data["command"], json.dumps(await self.snapshot()))
        self.assertEqual(git(Path(run["cwd"]), "rev-parse", "HEAD"), self.head)
        self.assertEqual(app.read_text(), "value = 4\n")
        await self.send(data, 409)
        self.assertEqual(len((await self.host.request("terminals"))["terminals"]), 1)
        self.assertEqual(len(await self.idle(self.lead, 0)), 2)

    async def test_host_rejects_dirty_or_mismatched_target_and_changed_turn(self):
        body = self.command()
        await self.send(body | {"action": "run"}, 400)
        await self.send(body | {"review": {**body["review"], "create": True}}, 400)
        for fields in ({"head": "a" * 40}, {"reports": ["f" * 32]}, {"turn": 1}):
            attempt = self.command()
            attempt["review"].update(fields)
            self.assertEqual((await self.send(attempt))["reason"], "review_stale")
        extra = self.repo / "extra"
        extra.touch()
        self.assertEqual((await self.send(body))["reason"], "review_dirty")
        extra.unlink()
        await self.acp("prompt", id=self.lead, turn=0, text="Different work")
        self.assertEqual((await self.send(self.command()))["reason"], "review_stale")
        self.assertFalse((await self.host.request("terminals"))["terminals"])

    async def test_unknown_reconciles_exact_host_receipt_without_resending_command(
        self,
    ):
        data = self.command(command="printf once > receipt")
        sent = []

        async def drop(path, body=None, **kwargs):
            reply = await self.host.request(path, body, **kwargs)
            if path == "review-checks":
                sent.append(body)
                if body["action"] == "run":
                    raise TimeoutError
            return reply

        with patch.object(self.remote, "request", drop):
            run = await self.send(data)
            self.assertEqual(run["state"], "unknown")
            self.assertNotIn("target", run)
            await self.send(data, 409)
            lookup = {"id": run["id"], "action": "recover"}
            result = await self.result(await self.send(lookup))
            self.assertEqual(result["state"], "passed")
            await self.send(lookup, 409)
        self.assertEqual([r["action"] for r in sent], ["run", "lookup"])
        self.assertNotIn("argv", sent[1])
        self.assertNotIn(data["command"], json.dumps(sent[1]))
        self.assertEqual((self.repo / "receipt").read_text(), "once")
        wrong = {**sent[1], "cwd": str(self.peer)}
        with self.assertRaises(HostError) as error:
            await self.host.request("review-checks", wrong)
        self.assertEqual(error.exception.status, 404)

    async def test_old_host_has_no_unchecked_fallback(self):
        async def old(path, body):
            self.assertEqual(path, "review-checks")
            raise HostError(404, "Not Found")

        with patch.object(self.remote, "request", old):
            run = await self.send(self.command())
            self.assertEqual(
                (run["state"], run["reason"]), ("skipped", "review_unsupported")
            )
        self.assertFalse((await self.host.request("terminals"))["terminals"])
