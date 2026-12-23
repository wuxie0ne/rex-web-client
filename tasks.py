"""Shared ADE task metadata across the configured execution hosts."""

import asyncio
import os
import re
import shlex
import time

from aiohttp import ClientError, web

import files
import session_ops
import worktrees
from ade import gateway
from ade.endpoint import HostError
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
        require(isinstance(sid, str) and isinstance(bid, str))
        require(
            (
                session_ops.SID.fullmatch(sid)
                and bid.startswith("block:")
                and ID.fullmatch(bid[6:])
            )
            or (ID.fullmatch(bid) and sid in ("term:" + bid, "agent:" + bid))
        )
        require(isinstance(target["label"], str) and len(target["label"]) <= 256)
    require(len({target_key(t) for t in targets}) == len(targets))


async def prepare(registry, task, options):
    require(isinstance(options, dict))
    command = options.pop("command", None)
    require(
        options.keys()
        in ({"host", "program", "cwd"}, {"host", "program", "cwd", "branch", "base"})
    )
    host, program, cwd = options["host"], options["program"], options["cwd"]
    host_id(host)
    require(registry.available(host))
    if program == "custom":
        require(
            isinstance(command, str) and command.isprintable() and len(command) <= 4096
        )
        try:
            argv = shlex.split(command)
        except ValueError:
            raise web.HTTPBadRequest(text="请检查程序名和参数的引号")
        require(argv and argv[0] and not argv[0].startswith("-") and len(argv) <= 128)
    else:
        require(command is None and program in PROGRAMS)
        argv = None if program == "shell" else [program]
    require(isinstance(cwd, str))
    try:
        validate(cwd)
    except ValueError:
        raise web.HTTPBadRequest(text="无法获取当前目录")
    require(cwd.startswith("/") or (program == "shell" and not cwd))
    if cwd and host == registry.local and not os.path.isdir(cwd):
        raise web.HTTPBadRequest(text="无法获取当前目录")
    # One task version can reserve exactly one start. Keep arguments out of
    # shared task state and give each checkout a predictable distinct label.
    suffix = "-" + str(task["version"]) if task["version"] else ""
    label = "ade-" + task["id"][:8] + suffix
    launch = {**options, "state": "starting", "label": label}
    if "branch" in options:
        require((host == registry.local or host in registry.ade) and cwd)
        details = {
            "cwd": cwd,
            "base": options["base"],
            "branch": options["branch"],
            "label": label,
        }
        if endpoint := registry.ade.get(host):
            try:
                response = await endpoint.request(
                    "worktree", {**details, "create": False}
                )
            except HostError as exc:
                if exc.status == 409:
                    raise web.HTTPConflict(text="仓库已变化，请重新检查")
                raise web.HTTPBadRequest(text="请检查仓库和分支名称")
            except (OSError, ClientError):
                raise web.HTTPBadGateway(text="无法连接 ADE 主机")
            dest = response["cwd"]
        else:
            dest = await worktrees.destination(**details)
        launch.update(source=cwd, cwd=dest)
    return launch, argv


async def start(request, task, argv):
    launch = task["launches"][-1]
    host, cwd = launch["host"], launch["cwd"]
    registry = request.app[REGISTRY]

    def permitted():
        return request[files.AUTHORIZED]() and registry.available(host)

    if not permitted():
        return "stopped"
    endpoint = registry.ade.get(host)
    if "branch" in launch:
        if endpoint:
            origin = {key: launch[key] for key in ("branch", "base", "label")}
            result = await endpoint.request(
                "worktree",
                {
                    **origin,
                    "cwd": launch["source"],
                    "create": True,
                },
            )
            created = result["created"]
        else:
            created = await worktrees.create(
                launch["source"], launch["branch"], cwd, launch["base"]
            )
        if not created:
            return "worktree"
    data = {
        "action": "create",
        "key": task["id"] + "-" + str(task["version"]),
        "label": launch["label"],
        **({"cwd": cwd} if cwd else {}),
    }
    if endpoint:
        if not permitted():
            return "stopped"
        result = await gateway.change(endpoint, data, argv=argv)
    else:
        async with asyncio.timeout(25), Rex(await registry.path(host)) as r:
            if not permitted():
                return "stopped"
            result = await session_ops.change(r, data, argv=argv)
    verified = result.pop("cwd_verified", True)
    launch["target"] = {"host": host, **result}
    task["targets"].append(launch["target"])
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
            if "launch" in task:
                old = task.pop("launch")
                old["label"] = "ade-" + task["id"][:8]
                for target in task["targets"]:
                    if (
                        target["host"] == old["host"]
                        and target["label"] == old["label"]
                    ):
                        old["target"] = target
                task["launches"] = [old]
            for launch in task.get("launches", ()):
                if launch["state"] == "starting":
                    launch["state"] = "unknown"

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
            launching = "launch" in data
            if launching:
                require(len(data["targets"]) < 32 and not data["archived"])
                launch, argv = await prepare(
                    request.app[REGISTRY], data, data.pop("launch")
                )
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest()
        records = self.snapshot["tasks"]
        previous = records.get(data["id"], {})
        if (
            previous.get("version", 0) != data["version"]
            or any(item["state"] == "starting" for item in previous.get("launches", ()))
            or (launching and data["targets"] != previous.get("targets", []))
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
        history = previous.get("launches", [])
        if launching:
            data["launches"] = [*history, launch]
        elif history:
            data["launches"] = history
        # Reserve this start durably before either Git or a terminal launch can have effects.
        record = await self.save(data)
        if launching:
            task = {
                **record,
                "targets": record["targets"].copy(),
                "launches": [*history, launch.copy()],
            }
            try:
                state = await start(request, task, argv)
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
            task["launches"][-1]["state"] = state
            record = await self.save(task)
        return web.json_response(record)


def register(app, path):
    store = Tasks(path)
    app.router.add_get("/api/tasks", store.api, allow_head=False)
    app.router.add_post("/api/tasks", store.api)
    app.router.add_get("/api/sync/tasks/events", store.events)
    app.router.add_get(
        "/api/{host}/files/task-repo", worktrees.repo_info, allow_head=False
    )
    app.on_shutdown.append(store.shutdown)
    return store
