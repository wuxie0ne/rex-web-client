"""Run explicit checks in independent terminals. Never send keys to task panes."""

import asyncio
import time

from aiohttp import ClientError, web

import files
import session_ops
from ade import gateway
from file_worker import validate
from machines import REGISTRY
from rexapi import TERM, Rex, attach
from tasks import ID, host_lookup, permitted, require, target_key

ERRORS = (ClientError, OSError, ValueError, RuntimeError, KeyError, IndexError)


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

    async def start(self, request, task, data, lookup):
        require(
            data.keys()
            == {
                "action",
                "id",
                "version",
                "source",
                "name",
                "cwd",
                "command",
                "remember",
            }
        )
        key, cwd, command = data["id"], data["cwd"], data["command"]
        require(isinstance(key, str) and ID.fullmatch(key))
        require(type(data["version"]) is int and type(data["remember"]) is bool)
        name = session_ops.name(data["name"])
        try:
            validate(cwd)
        except ValueError:
            raise web.HTTPBadRequest(text="无法获取当前目录")
        require(cwd.startswith("/") and cwd.isprintable())
        require(
            isinstance(command, str)
            and command.strip()
            and len(command) <= 8000
            and "\0" not in command
        )
        if task["version"] != data["version"] or task["archived"]:
            raise web.HTTPConflict(text="任务已更新，请核对最新内容")
        require(data["source"] in task["targets"])
        source = data["source"]
        host, sid, bid = target_key(source)
        registry = request.app[REGISTRY]
        endpoint = lookup(host)
        require(registry.available(host))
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

        def check_start():
            if (
                not permitted(request, host, endpoint)
                or self.store.snapshot["tasks"][task["id"]] is not task
            ):
                raise RuntimeError()

        await self.save(run)
        sent = False
        try:
            check_start()
            if endpoint:
                args = {
                    "action": "create",
                    "label": run["label"],
                    "key": "check-" + key,
                    "cwd": cwd,
                    "argv": options(cwd, command)["command"],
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
        except ERRORS:
            if run["state"] == "starting":
                state = "unknown" if sent else "skipped"
                await self.save({**run, "state": state, "finished": now()})
        if not request[files.AUTHORIZED]():
            raise web.HTTPUnauthorized()
        return self.store.snapshot["checks"][key]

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
        if data.get("action") == "run":
            return web.json_response(await self.start(request, task, data, lookup))
        require(data.keys() == {"action", "id"} and isinstance(data["id"], str))
        run = self.store.snapshot["checks"].get(data["id"])
        if not run or run["task_id"] != task_id:
            raise web.HTTPNotFound()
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
