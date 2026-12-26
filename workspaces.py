"""One versioned layout for the signed-in users of this Rex Web instance."""

from aiohttp import web

from browser_session import require_authorized
from machines import HOST_ID
from resource_paths import COMMIT, validate_path
from shared_state import SharedState, supports_commit_ranges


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
            fields(target, "host", "session_id", "block_id", "label", "view")
            require(isinstance(target.get("label", ""), str))
            block = target.get("block_id")
            require(isinstance(block, str) and block)
            pair = session(target)
            if pair[1].startswith("view:") or "view" in target:
                require(pair[1] == "view:" + block)
                view = target.get("view")
                fields(view, "kind", "path", "base", "head")
                require(view.get("kind") in ("files", "changes", "preview"))
                if "base" in view:
                    require(
                        view["kind"] == "changes"
                        and isinstance(view["base"], str)
                        and COMMIT.fullmatch(view["base"])
                    )
                if "head" in view:
                    require(
                        "base" in view
                        and isinstance(view["head"], str)
                        and COMMIT.fullmatch(view["head"])
                        and len(view["head"]) == len(view["base"])
                    )
                path = view.get("path")
                require(isinstance(path, str) and path.startswith("/"))
                try:
                    validate_path(path)
                except ValueError:
                    raise web.HTTPBadRequest()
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


def require_layout_support(request, groups):
    # Old clients can silently turn a commit comparison into working changes
    # on display and then save that interpretation over the shared layout.
    if supports_commit_ranges(request):
        return

    def pinned(node):
        if "children" in node:
            return any(pinned(child) for child in node["children"])
        return "head" in node.get("target", {}).get("view", {})

    if any(pinned(tab["layout"]) for group in groups or [] for tab in group["tabs"]):
        raise web.HTTPPreconditionFailed(text="Reload to use commit comparisons")


class Workspaces(SharedState):
    def __init__(self, path):
        super().__init__(path, {"revision": 0, "workspaces": None})
        if self.snapshot["workspaces"] is not None:
            validate(self.snapshot["workspaces"])

    async def api(self, request):
        if request.method == "GET":
            require_layout_support(request, self.snapshot["workspaces"])
            return web.json_response(self.snapshot)
        try:
            body = await request.clone(client_max_size=1024 * 1024).json()
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest()
        if not isinstance(body, dict) or type(body.get("revision")) is not int:
            raise web.HTTPBadRequest()
        require_authorized(request)
        # No await between compare and replace. The single service process
        # serializes writers, including concurrent first-time imports.
        # Check after the body read and before disclosing a conflict snapshot.
        require_layout_support(request, self.snapshot["workspaces"])
        if body["revision"] != self.snapshot["revision"]:
            return web.json_response(self.snapshot, status=409)
        groups = body.get("workspaces")
        validate(groups)
        require_layout_support(request, groups)
        revision = body["revision"] + 1
        snapshot = {"revision": revision, "workspaces": groups}
        self.replace(snapshot)
        return web.json_response({"revision": revision})
