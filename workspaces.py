"""One versioned layout for the signed-in users of this Rex Web instance."""

import asyncio
import json
import os
from tempfile import NamedTemporaryFile

from aiohttp import web

import files
from machines import HOST_ID


def validate(groups):
    ids, owners, panes = set(), {}, set()

    def require(ok):
        if not ok:
            raise web.HTTPBadRequest()

    def fields(obj, *keys):
        require(isinstance(obj, dict) and obj.keys() <= set(keys))

    def identity(item):
        key = item.get("id")
        require(isinstance(key, str) and key and key not in ids)
        ids.add(key)
        require(isinstance(item.get("name", ""), str))

    def session(target):
        pair = target.get("host"), target.get("session_id")
        require(all(isinstance(s, str) and s for s in pair))
        require(HOST_ID.fullmatch(pair[0]))
        return pair

    def leaves(node, index, depth=0):
        require(depth <= 3 and isinstance(node, dict))
        if "children" in node:
            fields(node, "children", "direction", "ratio")
            require(node.get("direction") in ("horizontal", "vertical"))
            ratio = node.get("ratio")
            require(type(ratio) in (float, int) and 0 < ratio < 2)
            children = node["children"]
            require(isinstance(children, list) and len(children) == 2)
            return sum(leaves(child, index, depth + 1) for child in children)
        fields(node, "target")
        if "target" in node:
            target = node["target"]
            fields(target, "host", "session_id", "block_id", "label")
            require(isinstance(target.get("label", ""), str))
            block = target.get("block_id")
            require(isinstance(block, str) and block)
            pair = session(target)
            require(owners.get(pair, 0) == index and (pair, block) not in panes)
            panes.add((pair, block))
        return 1

    require(isinstance(groups, list) and groups)
    for index, group in enumerate(groups):
        fields(group, "id", "name", "members", "tabs")
        identity(group)
        require(group.get("name", "").strip() if index else group["id"] == "unassigned")
        require(isinstance(group.get("members"), list))
        for member in group["members"]:
            fields(member, "host", "session_id")
            pair = session(member)
            require(index and pair not in owners)
            owners[pair] = index
    for index, group in enumerate(groups):
        require(isinstance(group.get("tabs"), list) and group["tabs"])
        for tab in group["tabs"]:
            fields(tab, "id", "name", "layout")
            identity(tab)
            require(leaves(tab.get("layout"), index) <= 4)


class Workspaces:
    def __init__(self, path):
        self.path = path
        self.clients = set()
        self.snapshot = {"revision": 0, "workspaces": None}
        if path.exists():
            self.snapshot = json.loads(path.read_text())
            validate(self.snapshot["workspaces"])

    async def api(self, request):
        if request.method == "GET":
            return web.json_response(self.snapshot)
        try:
            body = await request.clone(client_max_size=1024 * 1024).json()
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest()
        if not isinstance(body, dict) or type(body.get("revision")) is not int:
            raise web.HTTPBadRequest()
        # No await between compare and replace. The single service process
        # serializes writers, including concurrent first-time imports.
        if body["revision"] != self.snapshot["revision"]:
            return web.json_response(self.snapshot, status=409)
        groups = body.get("workspaces")
        validate(groups)
        revision = body["revision"] + 1
        snapshot = {"revision": revision, "workspaces": groups}
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=self.path.parent, mode="w", delete_on_close=False
        ) as f:
            json.dump(snapshot, f)
            f.close()
            os.replace(f.name, self.path)
        self.snapshot = snapshot
        await asyncio.gather(
            *(ws.send_json(revision) for ws in self.clients), return_exceptions=True
        )
        return web.json_response({"revision": revision})

    async def events(self, request):
        ws = web.WebSocketResponse(heartbeat=30)
        request[files.STREAM] = ws
        await ws.prepare(request)
        self.clients.add(ws)
        try:
            await ws.send_json(self.snapshot["revision"])
            async for _ in ws:
                break
        finally:
            self.clients.discard(ws)
        return ws

    async def shutdown(self, app):
        await asyncio.gather(*(ws.close() for ws in self.clients))
