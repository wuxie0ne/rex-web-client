"""Run explicit checks in independent terminals. Never send keys to task panes."""

import asyncio
import time

from aiohttp import ClientError, web

import files
import git_review
import session_ops
from ade import gateway, review_checks
from ade.endpoint import HostError
from file_worker import validate
from machines import REGISTRY
from rexapi import TERM, Rex, attach
from tasks import ID, host_lookup, permitted, require, target_key

ERRORS = (ClientError, OSError, ValueError, RuntimeError, KeyError, IndexError)
REVIEW_REJECTIONS = {
    "review_git",
    "review_missing",
    "review_worktree",
    "review_range",
    "review_dirty",
    "review_unavailable",
    "review_exists",
    "review_create",
    "review_uncertain",
    "review_stale",
}


def review_request(run, action):
    return {
        "action": action,
        "run": run["id"],
        "agent": run["source"]["block_id"],
        "review": run["review"],
        "cwd": run["cwd"],
    }


def rejection(exc):
    if exc.status == 404:
        return "review_unsupported"
    if (
        exc.status == 409
        and isinstance(exc.error, str)
        and exc.error in REVIEW_REJECTIONS
    ):
        return exc.error


def valid_observation(run, record):
    # A host reports current state. It cannot pick a third path for the UI
    # or supply a replacement revision for the historical comparison.
    unavailable = (
        "review_missing",
        "review_worktree",
        "review_range",
        "review_git",
        "review_unavailable",
    )
    if (
        not isinstance(record, dict)
        or record.keys() != {"run", "source", "checkout", "head"}
        or record["run"] != run["id"]
        or record["source"] not in ("ready", *unavailable)
    ):
        return False
    status, head = record["checkout"], record["head"]
    if status in unavailable:
        return head is None
    expected = run["review"]["head"]
    return (
        status in ("ready", "review_dirty", "review_moved")
        and isinstance(head, str)
        and git_review.COMMIT.fullmatch(head) is not None
        and len(head) == len(expected)
        and (status == "review_moved") == (head != expected)
    )


async def review_terminal(endpoint, run, argv=None):
    body = review_request(run, "lookup" if argv is None else "run")
    if argv is not None:
        body["argv"] = argv
    response = await endpoint.request("review-checks", body)
    row = response.get("terminal") if isinstance(response, dict) else None
    if not (
        isinstance(row, dict)
        and response.get("run") == run["id"]
        and row.get("label") == run["label"]
        and isinstance(row.get("id"), str)
        and ID.fullmatch(row["id"])
    ):
        raise RuntimeError()
    return row


def now():
    return int(time.time() * 1000)


def outcome(code):
    return {
        "state": "passed" if code == 0 else "failed",
        "exit_code": code,
        "finished": now(),
    }


def exit_code(process):
    code = (process.get("last_exit") or {}).get("exit_code")
    return code if type(code) is int else None


def options(cwd, command):
    # Rex can fall back to HOME. Require an explicit cd even if the launch
    # cwd was accepted. Pass both strings verbatim as separate arguments.
    return {
        "cwd": cwd,
        "shell": "none",
        "command": [
            "/bin/sh",
            "-c",
            'CDPATH= cd "$1" || exit 125; exec /bin/sh -c "$2"',
            "rex-check",
            cwd,
            command,
        ],
        # Retain the process result and scrollback across browser disconnects.
        "exit": {"on_completion": False},
    }


class Checks:
    def __init__(self, store):
        self.store = store

    def evidence(self, host, agent, key):
        """Only a completed, host-confirmed run on this lead's task can be attached."""
        require(isinstance(key, str) and ID.fullmatch(key))
        require(isinstance(agent, str) and ID.fullmatch(agent))
        snapshot = self.store.snapshot
        run = snapshot["checks"].get(key)
        task = run and snapshot["tasks"].get(run["task_id"])
        if (
            not task
            or task["archived"]
            or "review" not in run
            or run["state"] not in ("passed", "failed")
            or type(run.get("exit_code")) is not int
            or run.get("target", {}).get("host") != host
            or target_key(run["source"]) != (host, "agent:" + agent, agent)
            or not any(
                target_key(row) == target_key(run["source"]) for row in task["targets"]
            )
        ):
            raise web.HTTPConflict()
        return {
            **{k: run[k] for k in ("id", "name", "cwd", "started", "exit_code")},
            **{k: run["review"][k] for k in ("source", "base", "head")},
        }

    def tracked(self, host):
        return [
            run
            for run in self.store.snapshot["checks"].values()
            if run["state"] == "running" and run["source"]["host"] == host
        ]

    async def save(self, *changes):
        snapshot = self.store.snapshot
        checks = {**snapshot["checks"], **{run["id"]: run for run in changes}}
        await self.store.replace(
            {**snapshot, "checks": checks, "revision": snapshot["revision"] + 1}
        )

    async def observe(self, tracked, blocks, *, full):
        # Only reconcile runs that already existed when the read began. An
        # older activity snapshot must not overwrite a stop or a newer run.
        if not tracked:
            return
        live = {(b["session_id"], b["block_id"]): b for b in blocks}
        updates = []
        for run in tracked:
            if run is not self.store.snapshot["checks"].get(run["id"]):
                continue
            _, sid, bid = target_key(run["target"])
            item = live.get((sid, bid))
            if item and type(code := item.get("exit_code")) is int:
                updates.append({**run, **outcome(code)})
            elif full and (not item or item.get("live") is False):
                updates.append({**run, "state": "unknown", "finished": now()})
        if updates:
            await self.save(*updates)

    async def inspect(self, task, data, endpoint, lookup):
        # This read never accepts a command, creates a checkout or reserves a run.
        require(not data["review"]["create"])
        expected = {
            "run": data["id"],
            "cwd": data["cwd"],
            "head": data["review"]["head"],
        }
        result = {"reason": "review_unavailable"}
        try:
            response = await endpoint.request(
                "review-checks", review_request(data, "inspect")
            )
            if response == expected:
                result = expected
        except HostError as exc:
            if reason := rejection(exc):
                result = {"reason": reason}
        except ERRORS:
            pass
        lookup(data["source"]["host"])
        if self.store.snapshot["tasks"].get(task["id"]) is not task:
            raise web.HTTPConflict(text="任务已更新，请核对最新内容")
        return result

    async def inspect_record(self, run, lookup):
        require("review" in run)
        host = run["source"]["host"]
        endpoint = lookup(host)
        if not endpoint:
            raise web.HTTPConflict(text="无法连接 ADE 主机")
        result = {"reason": "review_unavailable"}
        try:
            response = await endpoint.request(
                "review-checks", review_request(run, "inspect_record")
            )
            if valid_observation(run, response):
                result = response
        except HostError as exc:
            if exc.status in (400, 404):
                result = {"reason": "review_unsupported"}
        except ERRORS:
            pass
        lookup(host)
        if self.store.snapshot["checks"].get(run["id"]) is not run:
            raise web.HTTPConflict(text="验证状态已变化，请刷新")
        return result

    async def start(self, request, task, data, lookup):
        inspect = data["action"] == "inspect_review"
        fixed = inspect or data["action"] == "run_review"
        fields = {"action", "id", "version", "source", "cwd"}
        if not inspect:
            fields.update(("name", "command", "remember"))
        if fixed:
            fields.add("review")
        require(data.keys() == fields)
        key, cwd = data["id"], data["cwd"]
        require(isinstance(key, str) and ID.fullmatch(key))
        require(type(data["version"]) is int)
        try:
            validate(cwd)
        except ValueError:
            raise web.HTTPBadRequest(text="无法获取当前目录")
        require(cwd.startswith("/") and cwd.isprintable())
        if task["version"] != data["version"] or task["archived"]:
            raise web.HTTPConflict(text="任务已更新，请核对最新内容")
        require(data["source"] in task["targets"])
        source = data["source"]
        host, sid, bid = target_key(source)
        registry = request.app[REGISTRY]
        endpoint = lookup(host)
        require(registry.available(host))
        if fixed:
            require(
                endpoint
                and sid == "agent:" + bid
                and review_checks.valid(key, cwd, data["review"])
            )
        if inspect:
            return await self.inspect(task, data, endpoint, lookup)
        name = session_ops.name(data["name"])
        command = data["command"]
        require(
            type(data["remember"]) is bool
            and isinstance(command, str)
            and command.strip()
            and len(command) <= 8000
            and "\0" not in command
        )
        snapshot = self.store.snapshot
        if key in snapshot["checks"] or any(
            other["task_id"] == task["id"]
            and other["name"] == name
            and other["source"]["host"] == host
            and other["cwd"] == cwd
            and other["state"] in ("starting", "running")
            for other in snapshot["checks"].values()
        ):
            raise web.HTTPConflict(text="验证已提交，请先检查运行记录")
        run = {
            "id": key,
            "task_id": task["id"],
            "source": source,
            "label": "check-" + key[:8],
            "state": "starting",
            "started": now(),
            "order": snapshot["revision"] + 1,
            "name": name,
            "cwd": cwd,
        }
        if data["remember"]:
            run["command"] = command
        if fixed:
            run["review"] = data["review"]

        await self.save(run)
        return await self.dispatch(request, task, endpoint, run, command)

    async def dispatch(self, request, task, endpoint, run, command):
        registry = request.app[REGISTRY]
        host, sid, bid = target_key(run["source"])
        key, cwd = run["id"], run["cwd"]

        def check_start():
            if (
                not permitted(request, host, endpoint)
                or self.store.snapshot["tasks"][task["id"]] is not task
            ):
                raise RuntimeError()

        sent = False
        try:
            check_start()
            if endpoint:
                argv = options(cwd, command)["command"]
                if "review" in run:
                    sent = True
                    created = await review_terminal(endpoint, run, argv)
                else:
                    args = {
                        "action": "create",
                        "label": run["label"],
                        "key": "check-" + key,
                        "cwd": cwd,
                        "argv": argv,
                    }
                    if sid == "agent:" + bid:
                        agents = (await endpoint.request("agents"))["agents"]
                        check_start()
                        if not any(a["id"] == bid for a in agents):
                            raise RuntimeError()
                    else:
                        args["source"] = gateway.terminal_id(sid, bid)
                    sent = True
                    created = await endpoint.request("terminals", args)
                # A reply from a replaced host cannot identify a target there
                # now. A lost login alone still permits recording the receipt.
                if registry.ade.get(host) is not endpoint:
                    raise RuntimeError()
                target = {"host": host, **gateway.target(created)}
                run = {**run, "target": target, "state": "running"}
                await self.save(run)
                if not permitted(request, host, endpoint):
                    raise RuntimeError()
                row = await gateway.describe(
                    endpoint, target["session_id"], target["block_id"]
                )
                code = row["exit_code"]
            else:
                async with asyncio.timeout(25), Rex(await registry.path(host)) as r:
                    await attach(r, sid, bid)
                    check_start()
                    block = {
                        "flavor": TERM + ".shell",
                        "options": options(cwd, command),
                    }
                    sent = True
                    created = await r.call(
                        "session.create",
                        label=run["label"],
                        idempotency_key="rex-check-" + key,
                        initial_windows=[{"layout": {"block": block}}],
                    )
                    ref = {
                        "session_id": created["session_id"],
                        "block_id": created["initial_windows"][0]["block_ids"][0],
                    }
                    target = {"host": host, **ref, "label": run["label"]}
                    run = {**run, "target": target, "state": "running"}
                    await self.save(run)
                    # A short check may have exited before we stored its block ID.
                    await attach(r, ref["session_id"], ref["block_id"])
                    process = await r.call(TERM + ".process", **ref, args={})
                    code = exit_code(process)
            if type(code) is int and self.store.snapshot["checks"][key] is run:
                await self.save({**run, **outcome(code)})
        except ERRORS as exc:
            if run["state"] == "starting":
                # Only explicit refusals before PTY reservation establish
                # non-delivery. A partial checkout can still need attention.
                if (
                    "review" in run
                    and isinstance(exc, HostError)
                    and (reason := rejection(exc))
                ):
                    sent = False
                    run = {**run, "reason": reason}
                state = "unknown" if sent else "skipped"
                await self.save({**run, "state": state, "finished": now()})
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        return self.store.snapshot["checks"][key]

    async def recover(self, request, run, lookup):
        # A lookup can reconnect an acknowledged process even if the original
        # ACP conversation or checkout no longer exists. It cannot create one.
        if not run.get("review") or run["state"] != "unknown" or "target" in run:
            raise web.HTTPConflict(text="验证状态已变化，请刷新")
        host = run["source"]["host"]
        endpoint = lookup(host)
        if not endpoint or not permitted(request, host, endpoint):
            raise web.HTTPConflict(text="无法连接 ADE 主机")
        try:
            row = await review_terminal(endpoint, run)
        except ERRORS:
            raise web.HTTPConflict(text="未找到匹配的验证记录，请先检查终端列表")
        lookup(host)
        if self.store.snapshot["checks"].get(run["id"]) is not run:
            raise web.HTTPConflict(text="验证状态已变化，请刷新")
        result = {**run, "target": {"host": host, **gateway.target(row)}}
        result.pop("acknowledged", None)
        if type(code := row.get("exit_code")) is int:
            result.update(outcome(code))
        elif row.get("live") is True:
            result.pop("finished", None)
            result["state"] = "running"
        await self.save(result)
        files.require_authorized(request)
        return result

    async def close(self, request, run, lookup):
        if "target" not in run or run.get("closed"):
            raise web.HTTPConflict(text="验证状态已变化，请刷新")
        host, sid, bid = target_key(run["target"])
        registry = request.app[REGISTRY]
        endpoint = lookup(host)
        if not registry.available(host):
            raise web.HTTPNotFound()
        try:
            if endpoint:
                row = await gateway.describe(endpoint, sid, bid)
                lookup(host)
                code = row["exit_code"]
                if (
                    row["label"] != run["label"]
                    or self.store.snapshot["checks"][run["id"]] is not run
                    or (run["state"] != "running" and code is None)
                ):
                    raise web.HTTPConflict(text="验证状态已变化，请刷新")
                await gateway.change(
                    endpoint,
                    {
                        "action": "destroy",
                        "session_id": sid,
                        "expected": run["label"],
                        "confirm": run["label"],
                    },
                )
            else:
                async with asyncio.timeout(25), Rex(await registry.path(host)) as r:
                    view = (await r.call("session.attach", session_id=sid))["view"]
                    if view["label"] != run["label"]:
                        raise web.HTTPConflict(text="会话名称已变化，请刷新后再操作")
                    ref = {"session_id": sid, "block_id": bid}
                    process = await r.call(TERM + ".process", **ref, args={})
                    code = exit_code(process)
                    if (
                        not request[files.AUTHORIZED]()
                        or not registry.available(host)
                        or self.store.snapshot["checks"][run["id"]] is not run
                        or (run["state"] != "running" and code is None)
                    ):
                        raise web.HTTPConflict(text="验证状态已变化，请刷新")
                    # A user may have added siblings. Close only the original block.
                    await r.call("block.close", **ref)
        except ERRORS:
            raise web.HTTPBadGateway(text="结果未确认，请先刷新会话列表")
        # An observer may have seen the exit while the RPC was in flight, or
        # another device may have removed a saved command. Keep those edits.
        result = {**self.store.snapshot["checks"][run["id"]], "closed": True}
        if run["state"] == "running" and "exit_code" not in result:
            result.update(
                outcome(code)
                if code is not None
                else {"state": "stopped", "finished": now()}
            )
        await self.save(result)
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        return result

    async def api(self, request):
        task_id = request.match_info["task"]
        lookup = host_lookup(request)
        try:
            data = await request.clone(client_max_size=65536).json()
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest()
        require(isinstance(data, dict))
        task = self.store.snapshot["tasks"].get(task_id)
        if not task:
            raise web.HTTPNotFound()
        if data.get("action") in ("run", "run_review", "inspect_review"):
            return web.json_response(await self.start(request, task, data, lookup))
        require(data.keys() == {"action", "id"} and isinstance(data["id"], str))
        run = self.store.snapshot["checks"].get(data["id"])
        if not run or run["task_id"] != task_id:
            raise web.HTTPNotFound()
        if data["action"] == "inspect_record":
            return web.json_response(await self.inspect_record(run, lookup))
        if data["action"] == "recover":
            return web.json_response(await self.recover(request, run, lookup))
        if data["action"] in ("acknowledge", "forget"):
            require(run["state"] not in ("running", "starting"))
            if not request[files.AUTHORIZED]():
                raise web.HTTPUnauthorized()
            result = run.copy()
            if data["action"] == "forget":
                result.pop("command", None)
            else:
                result["acknowledged"] = True
            await self.save(result)
            return web.json_response(result)
        require(data["action"] == "close")
        return web.json_response(await self.close(request, run, lookup))


CHECKS = web.AppKey("task_checks", Checks)


def register(app, store):
    app[CHECKS] = Checks(store)
    app.router.add_post("/api/tasks/{task}/checks", app[CHECKS].api)
