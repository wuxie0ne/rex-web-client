"""Shared ADE task metadata. Rex owns processes and Git owns working trees."""

import asyncio
import os
import re
import time
from pathlib import Path

from aiohttp import ClientError, web

import files
import git_review
import session_ops
from file_worker import validate
from machines import HOST_ID, REGISTRY
from rexapi import Rex
from shared_state import SharedState

ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PROGRAMS = ("shell", "codex", "claude", "pi", "omp", "gemini")
FIELDS = {"id", "version", "title", "goal", "stage", "archived", "targets"}


def require(condition):
    if not condition:
        raise web.HTTPBadRequest()


def host_id(host):
    require(isinstance(host, str) and HOST_ID.fullmatch(host))


def target_key(target):
    return target["host"], target["session_id"], target["block_id"]


def check_task(data):
    require(isinstance(data, dict) and FIELDS <= data.keys() <= FIELDS | {"launch"})
    require(isinstance(data["id"], str) and ID.fullmatch(data["id"]))
    require(type(data["version"]) is int and data["version"] >= 0)
    data["title"] = session_ops.name(data["title"])
    goal = data["goal"]
    require(isinstance(goal, str) and len(goal) <= 8000 and "\0" not in goal)
    require(data["stage"] in ("active", "review", "done"))
    require(type(data["archived"]) is bool)
    targets = data["targets"]
    require(isinstance(targets, list) and len(targets) <= 32)
    for target in targets:
        require(
            isinstance(target, dict)
            and target.keys() == {"host", "session_id", "block_id", "label"}
        )
        host, sid, bid = target_key(target)
        host_id(host)
        require(isinstance(sid, str) and session_ops.SID.fullmatch(sid))
        require(
            isinstance(bid, str) and bid.startswith("block:") and ID.fullmatch(bid[6:])
        )
        require(isinstance(target["label"], str) and len(target["label"]) <= 256)
    require(len({target_key(t) for t in targets}) == len(targets))


async def repository(directory):
    code, out = await git_review.run_git(
        "-C", directory, "rev-parse", "--show-toplevel", "HEAD"
    )
    if code != 0:
        raise web.HTTPBadRequest(text="请选择有提交记录的本机 Git 仓库")
    path, _, base = out.decode("utf-8", "replace").rstrip("\n").rpartition("\n")
    require(path.startswith("/") and git_review.COMMIT.fullmatch(base))
    return {"root": path, "base": base}


async def repo_info(request):
    files.command(request)
    try:
        directory = git_review.directory(request.query.get("path", ""))
    except ValueError:
        raise web.HTTPBadRequest()
    return web.json_response(await repository(directory))


async def prepare(registry, key, options):
    require(
        isinstance(options, dict)
        and options.keys()
        in ({"host", "program", "cwd"}, {"host", "program", "cwd", "branch", "base"})
    )
    host, program, cwd = options["host"], options["program"], options["cwd"]
    host_id(host)
    require(registry.available(host) and program in PROGRAMS)
    require(isinstance(cwd, str))
    try:
        validate(cwd)
    except ValueError:
        raise web.HTTPBadRequest(text="无法获取当前目录")
    require(cwd.startswith("/") or (program == "shell" and not cwd))
    if cwd and host == registry.local and not os.path.isdir(cwd):
        raise web.HTTPBadRequest(text="无法获取当前目录")
    launch = {**options, "state": "starting"}
    if "branch" in options:
        require(host == registry.local and cwd)
        branch = options["branch"]
        require(isinstance(branch, str) and 0 < len(branch) <= 128)
        require(
            not branch.startswith("-") and "@{" not in branch and "\0" not in branch
        )
        code, _ = await git_review.run_git("check-ref-format", "--branch", branch)
        if code != 0:
            raise web.HTTPBadRequest(text="分支名称无效")
        repo = await repository(cwd)
        if options["base"] != repo["base"] or repo["root"] != cwd:
            raise web.HTTPConflict(text="仓库已变化，请重新检查")
        root = Path(cwd)
        require(root.name)
        dest = root.with_name(root.name + "-ade-" + key[:8])
        if os.path.lexists(dest):
            raise web.HTTPConflict(text="工作树目录已存在")
        launch.update(source=cwd, cwd=str(dest))
    return launch


async def start(request, task):
    launch = task["launch"]
    host, cwd = launch["host"], launch["cwd"]
    registry = request.app[REGISTRY]

    def permitted():
        return request[files.AUTHORIZED]() and registry.available(host)

    if not permitted():
        return "stopped"
    if "branch" in launch:
        # Never check out files in the user's current tree, reset an existing
        # branch, carry uncommitted changes across, or remove partial results.
        code, _ = await git_review.run_git(
            "-C",
            launch["source"],
            "-c",
            "core.hooksPath=/dev/null",
            "worktree",
            "add",
            "-b",
            launch["branch"],
            "--",
            cwd,
            launch["base"],
            timeout=60,
        )
        if code != 0:
            return "worktree"
    async with asyncio.timeout(25), Rex(await registry.path(host)) as r:
        if not permitted():
            return "stopped"
        result = await session_ops.change(
            r,
            {
                "action": "create",
                "key": task["id"],
                "label": "ade-" + task["id"][:8],
                **({"cwd": cwd} if cwd else {}),
            },
            agent=None if launch["program"] == "shell" else launch["program"],
        )
    verified = result.pop("cwd_verified", True)
    task["targets"] = [{"host": host, **result}]
    return "ready" if verified else "directory"


class Tasks(SharedState):
    def __init__(self, path):
        super().__init__(path, {"revision": 0, "tasks": {}})
        # A restart can interrupt a checkout or session.create. Leave enough
        # information for manual reconciliation. Never issue another command.
        for run in self.snapshot.setdefault("checks", {}).values():
            if run["state"] == "starting":
                run["state"] = "unknown"
        for task in self.snapshot["tasks"].values():
            if task.get("launch", {}).get("state") == "starting":
                task["launch"]["state"] = "unknown"

    async def save(self, task):
        record = {
            **task,
            "version": task["version"] + 1,
            "updated": int(time.time() * 1000),
        }
        await self.replace(
            {
                **self.snapshot,
                "revision": self.snapshot["revision"] + 1,
                "tasks": {**self.snapshot["tasks"], record["id"]: record},
            }
        )
        return record

    async def api(self, request):
        if request.method == "GET":
            return web.json_response(self.snapshot)
        try:
            data = await request.clone(client_max_size=65536).json()
            check_task(data)
            if "launch" in data:
                require(
                    not data["version"] and not data["targets"] and not data["archived"]
                )
                data["launch"] = await prepare(
                    request.app[REGISTRY], data["id"], data["launch"]
                )
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest()
        records = self.snapshot["tasks"]
        previous = records.get(data["id"], {})
        if (
            previous.get("version", 0) != data["version"]
            or previous.get("launch", {}).get("state") == "starting"
        ):
            raise web.HTTPConflict(text="任务已更新，请核对最新内容")
        if not data["archived"]:
            keys = {target_key(t) for t in data["targets"]}
            for other in records.values():
                if (
                    other is not previous
                    and not other["archived"]
                    and any(target_key(t) in keys for t in other["targets"])
                ):
                    raise web.HTTPConflict(text="终端已关联其他任务")
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        if "launch" in previous:
            data["launch"] = previous["launch"]
        # Reserve this ID durably before either Git or Rex can have effects.
        record = await self.save(data)
        if record.get("launch", {}).get("state") == "starting":
            task = {**record, "launch": record["launch"].copy()}
            try:
                state = await start(request, task)
            except (
                ClientError,
                OSError,
                ValueError,
                RuntimeError,
                KeyError,
                IndexError,
                web.HTTPException,
            ):
                state = "unknown"
            task["launch"]["state"] = state
            record = await self.save(task)
        return web.json_response(record)


def register(app, path):
    store = Tasks(path)
    app.router.add_get("/api/tasks", store.api, allow_head=False)
    app.router.add_post("/api/tasks", store.api)
    app.router.add_get("/api/sync/tasks/events", store.events)
    app.router.add_get("/api/{host}/files/task-repo", repo_info, allow_head=False)
    app.on_shutdown.append(store.shutdown)
    return store
