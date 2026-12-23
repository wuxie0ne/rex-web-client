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
from git_review import COMMIT
from machines import HOST_ID, REGISTRY
from rexapi import Rex
from shared_state import SharedState, supports_commit_ranges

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


def host_lookup(request):
    # The body names the host. Pin ADE endpoints before reading it, then check
    # only that host. Re-enabling the same address installs a new endpoint.
    registry = request.app[REGISTRY]
    initial = registry.ade.copy()

    def lookup(host):
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        endpoint = initial.get(host)
        if registry.ade.get(host) is not endpoint:
            raise web.HTTPConflict(text="配置已更新，请刷新后重试")
        return endpoint

    return lookup


def permitted(request, host, endpoint):
    registry = request.app[REGISTRY]
    return (
        request[files.AUTHORIZED]()
        and registry.available(host)
        and registry.ade.get(host) is endpoint
    )


def rex_block(sid, bid):
    return (
        session_ops.SID.fullmatch(sid)
        and bid.startswith("block:")
        and ID.fullmatch(bid[6:])
    )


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
            rex_block(sid, bid)
            or (ID.fullmatch(bid) and sid in ("term:" + bid, "agent:" + bid))
        )
        require(isinstance(target["label"], str) and len(target["label"]) <= 256)
    require(len({target_key(t) for t in targets}) == len(targets))


def check_reference(registry, data):
    # References hold browser observations. Saving a path never probes a host
    # or copies its contents into the task document shared with other logins.
    keys = {"action", "id", "version"}
    require(isinstance(data, dict) and keys <= data.keys())
    require(isinstance(data["id"], str) and ID.fullmatch(data["id"]))
    require(type(data["version"]) is int and data["version"] >= 0)
    if data["action"] == "remove":
        require(data.keys() == keys)
        return
    require(
        data["action"] == "add"
        and data.keys() == keys | {"source", "digest", "format", "partial"}
        and isinstance(data["digest"], str)
        and re.fullmatch(r"[0-9a-f]{64}", data["digest"])
        and type(data["partial"]) is bool
    )
    source, fmt = data["source"], data["format"]
    require(
        isinstance(source, dict) and all(isinstance(v, str) for v in source.values())
    )
    host, kind = source.get("host"), source.get("kind")
    host_id(host)
    require(kind in ("terminal", "file", "diff"))
    if not registry.available(host) or (
        kind != "terminal" and host != registry.local and host not in registry.ade
    ):
        raise web.HTTPConflict(text="资料来源主机不可用或不支持此操作")
    if kind == "terminal":
        require(
            fmt == "screen"
            and source.keys() == {"kind", "host", "session_id", "block_id"}
        )
        _, sid, bid = target_key(source)
        if host in registry.ade:
            gateway.terminal_id(sid, bid)
        else:
            require(rex_block(sid, bid))
        return
    keys = {"kind", "host", "path"}
    path = source.get("path")
    validate(path)
    require(path.startswith("/") and path.split("/")[1] not in ("proc", "sys", "dev"))
    if kind == "file":
        require(source.keys() == keys and fmt in ("text", "image") and path != "/")
    else:
        if "head" in source:
            keys.add("head")
            require(
                COMMIT.fullmatch(source["head"])
                and len(source["head"]) == len(source.get("base", ""))
            )
        require(fmt == "diff" and source.keys() == keys | {"file", "base"})
        file = source["file"]
        require(file and not file.startswith("/") and file.split("/")[0] != ".git")
        validate(os.path.join(path, file))
        require(COMMIT.fullmatch(source["base"]))


async def prepare(registry, task, options, lookup):
    require(isinstance(options, dict))
    fields = {"host", "program", "cwd"}
    if options.get("program") == "acp":
        fields.add("profile")
    elif options.get("program") == "custom":
        fields.add("command")
    require(options.keys() in (fields, fields | {"branch", "base"}))
    host, program, cwd = options["host"], options["program"], options["cwd"]
    host_id(host)
    endpoint = lookup(host)
    require(registry.available(host))

    if program == "acp":
        profile = options["profile"]
        require(endpoint and isinstance(profile, str) and 0 < len(profile) <= 80)
        argv = None
    elif program == "custom":
        command = options.pop("command")
        require(
            isinstance(command, str) and command.isprintable() and len(command) <= 4096
        )
        try:
            argv = shlex.split(command)
        except ValueError:
            raise web.HTTPBadRequest(text="请检查程序名和参数的引号")
        require(argv and argv[0] and not argv[0].startswith("-") and len(argv) <= 128)
    else:
        require(program in PROGRAMS)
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
    if program == "acp":
        # Check the selected host before leaving a checkout for a stale profile.
        # The host validates it again when creating the conversation.
        try:
            listing = await endpoint.request("agents")
        except (HostError, OSError, ClientError, ValueError):
            raise web.HTTPBadGateway(text="无法连接 ADE 主机")
        lookup(host)
        profiles = listing.get("profiles") if isinstance(listing, dict) else None
        if not isinstance(profiles, list):
            raise web.HTTPBadGateway(text="无法连接 ADE 主机")
        if profile not in profiles:
            raise web.HTTPBadRequest(text="未找到所选配置")
        launch["key"] = task["id"] + "-" + str(task["version"] + 1)
    if "branch" in options:
        require((host == registry.local or endpoint) and cwd)
        details = {
            "cwd": cwd,
            "base": options["base"],
            "branch": options["branch"],
            "label": label,
        }
        if endpoint:
            try:
                response = await endpoint.request(
                    "worktree", {**details, "create": False}
                )
            except HostError as exc:
                if exc.status == 409:
                    raise web.HTTPConflict(text="仓库已变化，请重新检查")
                raise web.HTTPBadRequest(text="请检查仓库和分支名称")
            except (OSError, ClientError, ValueError):
                raise web.HTTPBadGateway(text="无法连接 ADE 主机")
            lookup(host)
            dest = response.get("cwd") if isinstance(response, dict) else None
            if not isinstance(dest, str) or not dest.startswith("/"):
                raise web.HTTPBadGateway(text="无法连接 ADE 主机")
        else:
            dest = await worktrees.destination(**details)
        launch.update(source=cwd, cwd=dest)
    return launch, argv, endpoint


def agent_intent(launch, action):
    return {"action": action, **{k: launch[k] for k in ("key", "profile", "cwd")}}


def agent_target(result):
    if not isinstance(result, dict):
        raise web.HTTPBadGateway()
    aid, name = result.get("id"), result.get("name")
    if not (
        isinstance(aid, str)
        and ID.fullmatch(aid)
        and isinstance(name, str)
        and name.isprintable()
        and name.strip()
        and len(name) <= 80
    ):
        raise web.HTTPBadGateway()
    return {"session_id": "agent:" + aid, "block_id": aid, "label": name}


async def start(request, task, argv, endpoint):
    launch = task["launches"][-1]
    host, cwd = launch["host"], launch["cwd"]
    registry = request.app[REGISTRY]

    if not permitted(request, host, endpoint):
        return "stopped"
    if "branch" in launch:
        if endpoint:
            origin = {key: launch[key] for key in ("branch", "base", "label")}
            try:
                result = await endpoint.request(
                    "worktree", {**origin, "cwd": launch["source"], "create": True}
                )
            except (HostError, OSError, ClientError, ValueError):
                return "worktree"
            created = isinstance(result, dict) and result.get("created") is True
        else:
            created = await worktrees.create(
                launch["source"], launch["branch"], cwd, launch["base"]
            )
        if not created:
            return "worktree"
    if not permitted(request, host, endpoint):
        return "stopped"
    if launch["program"] == "acp":
        # Acknowledgement identifies the conversation. ACP initialization and
        # any startup failure belong to that conversation. No prompt is sent.
        try:
            result = agent_target(
                await endpoint.request("agents", agent_intent(launch, "create"))
            )
        except HostError as exc:
            if exc.status in (400, 409) and exc.error in (
                "invalid_cwd",
                "unknown_profile",
                "limit",
            ):
                launch["error"] = exc.error
                return "stopped"
            raise
    else:
        data = {
            "action": "create",
            "key": task["id"] + "-" + str(task["version"]),
            "label": launch["label"],
            **({"cwd": cwd} if cwd else {}),
        }
        if endpoint:
            result = await gateway.change(endpoint, data, argv=argv)
        else:
            async with asyncio.timeout(25), Rex(await registry.path(host)) as r:
                if not permitted(request, host, endpoint):
                    return "stopped"
                result = await session_ops.change(r, data, argv=argv)
    if registry.ade.get(host) is not endpoint:
        return "unknown"
    verified = result.pop("cwd_verified", True)
    launch["target"] = {"host": host, **result}
    return "ready" if verified else "directory"


def visible_task(request, task):
    # Edits preserve references on the server. Older clients can still work
    # with the rest of the task without misreading a pinned comparison.
    if supports_commit_ranges(request) or not task.get("references"):
        return task
    return {
        **task,
        "references": [
            ref for ref in task["references"] if "head" not in ref["source"]
        ],
    }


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

    def occupied(self, targets, previous=None):
        keys = {target_key(t) for t in targets}
        return any(
            target_key(t) in keys
            for other in self.snapshot["tasks"].values()
            if other is not previous and not other["archived"]
            for t in other["targets"]
        )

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

    def current(self, tid, version, *, allow_archived=False):
        task = self.snapshot["tasks"].get(tid)
        if (
            not task
            or task["version"] != version
            or (task["archived"] and not allow_archived)
            or any(item["state"] == "starting" for item in task.get("launches", ()))
        ):
            raise web.HTTPConflict(text="任务已更新，请核对最新内容")
        return task

    async def references(self, request):
        try:
            data = await request.clone(client_max_size=32768).json()
            check_reference(request.app[REGISTRY], data)
        except (ValueError, RecursionError, web.HTTPBadRequest):
            raise web.HTTPBadRequest(text="请检查资料来源和格式") from None
        remove = data["action"] == "remove"
        task = self.current(
            request.match_info["task"], data["version"], allow_archived=remove
        )
        refs = task.get("references", [])
        if remove:
            kept = [ref for ref in refs if ref["id"] != data["id"]]
            if len(kept) == len(refs):
                raise web.HTTPConflict(text="任务已更新，请核对最新内容")
            refs = kept
        else:
            if any(
                ref["id"] == data["id"]
                or (ref["source"] == data["source"] and ref["digest"] == data["digest"])
                for ref in refs
            ):
                raise web.HTTPConflict(text="这份资料已关联到任务")
            if len(refs) >= 24:
                raise web.HTTPConflict(text="每个任务最多关联 24 份资料")
            ref = {k: data[k] for k in ("id", "source", "digest", "format", "partial")}
            refs = [*refs, {**ref, "created": int(time.time() * 1000)}]
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        record = await self.save({**task, "references": refs})
        return web.json_response(visible_task(request, record))

    async def recover(self, request):
        """Reconcile a lost acknowledgement. Only the task record may change."""
        lookup = host_lookup(request)
        try:
            body = await request.clone(client_max_size=1024).json()
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest()
        require(
            isinstance(body, dict)
            and body.keys() == {"version", "key"}
            and type(body["version"]) is int
            and isinstance(body["key"], str)
        )
        tid = request.match_info["task"]
        task = self.current(tid, body["version"])
        launch = next(
            (
                item
                for item in task.get("launches", ())
                if item.get("key") == body["key"]
                and item["program"] == "acp"
                and item["state"] in ("unknown", "conflict")
            ),
            None,
        )
        require(launch)
        host = launch["host"]
        endpoint = lookup(host)
        if not endpoint:
            raise web.HTTPConflict(text="无法连接 ADE 主机")
        try:
            reply = await endpoint.request(
                "agents", agent_intent(launch, "lookup_start")
            )
            target = {"host": host, **agent_target(reply)}
        except HostError as exc:
            if exc.status in (400, 404, 409):
                raise web.HTTPConflict(text="未找到匹配的启动记录，请检查对话列表")
            raise web.HTTPBadGateway()
        except (OSError, ClientError, ValueError):
            raise web.HTTPBadGateway()
        # The network round trip can outlive this login, host or task version.
        lookup(host)
        if self.snapshot["tasks"].get(tid) is not task:
            raise web.HTTPConflict(text="任务已更新，请核对最新内容")
        if launch.get("target", target) != target:
            raise web.HTTPConflict(text="未找到匹配的启动记录，请检查对话列表")
        if self.occupied([target], task):
            raise web.HTTPConflict(text="此对话已关联其他任务")
        targets = task["targets"].copy()
        if not any(target_key(t) == target_key(target) for t in targets):
            require(len(targets) < 32)
            targets.append(target)
        launches = [
            {**item, "target": target, "state": "ready"} if item is launch else item
            for item in task["launches"]
        ]
        record = await self.save({**task, "targets": targets, "launches": launches})
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        return web.json_response(visible_task(request, record))

    async def api(self, request):
        if request.method == "GET":
            snapshot = self.snapshot
            if not supports_commit_ranges(request):
                snapshot = dict(
                    snapshot,
                    tasks={
                        key: visible_task(request, value)
                        for key, value in snapshot["tasks"].items()
                    },
                )
            return web.json_response(snapshot)
        lookup = host_lookup(request)
        try:
            data = await request.clone(client_max_size=65536).json()
            check_task(data)
            launching = "launch" in data
            if launching:
                require(len(data["targets"]) < 32 and not data["archived"])
                launch, argv, endpoint = await prepare(
                    request.app[REGISTRY], data, data.pop("launch"), lookup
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
        if not data["archived"] and self.occupied(data["targets"], previous):
            raise web.HTTPConflict(text="终端已关联其他任务")
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        if "references" in previous:
            data["references"] = previous["references"]
        history = previous.get("launches", [])
        if launching:
            data["launches"] = [*history, launch]
        elif history:
            data["launches"] = history
        # Reserve this start durably before Git or a program launch can have effects.
        record = await self.save(data)
        if launching:
            task = {
                **record,
                "targets": record["targets"].copy(),
                "launches": [*history, launch.copy()],
            }
            try:
                state = await start(request, task, argv, endpoint)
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
            launch = task["launches"][-1]
            if target := launch.get("target"):
                # Another device can see the new pane on its host before this
                # acknowledgement arrives. Keep its claim and the launch record.
                if self.occupied([target]):
                    state = "conflict"
                else:
                    task["targets"].append(target)
            launch["state"] = state
            record = await self.save(task)
            if not request[files.AUTHORIZED]():
                raise web.HTTPUnauthorized()
        return web.json_response(visible_task(request, record))


def register(app, path):
    store = Tasks(path)
    app.router.add_get("/api/tasks", store.api, allow_head=False)
    app.router.add_post("/api/tasks", store.api)
    app.router.add_post("/api/tasks/{task}/recover", store.recover)
    app.router.add_post("/api/tasks/{task}/references", store.references)
    app.router.add_get("/api/sync/tasks/events", store.events)
    app.router.add_get(
        "/api/{host}/files/task-repo", worktrees.repo_info, allow_head=False
    )
    app.on_shutdown.append(store.shutdown)
    return store
