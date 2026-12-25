"""A bounded text view of live ACP events. Ignore thoughts and embedded media."""

import json
from collections import deque
from typing import NamedTuple

PLAN_EVENTS = ("plan", "plan_update", "plan_removed")


class Child(NamedTuple):
    id: str
    title: str


def child_session(item):
    """OpenCode can project a child onto the root ACP v1 session."""
    meta = item.get("_meta")
    key = "opencode/child-session"
    if not isinstance(meta, dict) or key not in meta:
        return None
    data = meta[key]
    session = data.get("id") if isinstance(data, dict) else None
    if not isinstance(session, str) or not 0 < len(session) <= 4096:
        # A broken marker must never make an event look like the root's.
        return Child("", "")
    title = data.get("title")
    if not isinstance(title, str) or title in (session, data.get("parentID")):
        title = ""
    return Child(session, "".join(c for c in title[:160] if c.isprintable()).strip())


def attribution(child):
    return {"child": {"title": child.title}} if child else {}


def plan_view(data, kind):
    """A bounded snapshot. The optional Markdown path is never resolved."""
    if kind == "markdown" and isinstance(data.get("content"), str):
        content = data["content"]
        view = {"type": "markdown", "content": content[:8192]}
        if len(content) > 8192:
            view["truncated"] = True
        return view
    entries = data.get("entries")
    if kind != "items" or not isinstance(entries, list):
        return None
    if not entries:
        return {}
    view = {"type": "items", "entries": []}
    if len(entries) > 32:
        view["truncated"] = True
    for entry in entries[:32]:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("content"), str)
            or entry.get("status") not in ("pending", "in_progress", "completed")
        ):
            view["truncated"] = True
            continue
        content = entry["content"]
        if len(content) > 256:
            view["truncated"] = True
        priority = entry.get("priority")
        view["entries"].append(
            {
                "content": content[:256],
                "status": entry["status"],
                "priority": priority if priority in ("high", "medium", "low") else None,
            }
        )
    return view


def clip(value, limit):
    if not isinstance(value, str):
        raise TypeError("Expected ACP text")
    return value if len(value) <= limit else value[:limit] + "…"


def reference(tool):
    ref = tool["toolCallId"]
    if not isinstance(ref, str) or not 0 < len(ref) <= 512:
        raise ValueError("Invalid tool ID")
    return ref


def describe(tool, prior, child):
    """Render only action details, without resolving links or executing content."""
    title = tool.get("title") or prior.get("text")
    # The projected tool ID starts with the private child session ID.
    if child and title == reference(tool):
        title = None
    title = title or ("" if child else reference(tool))
    previous = prior.get("detail", "")
    if len(previous) > 8192:
        # A later update cannot fill in an omitted portion of the proposal.
        return clip(title, 512), previous
    details = json.loads(previous) if previous else {}
    for key in ("locations", "rawInput", "content"):
        if tool.get(key):
            details[key] = tool[key]
    detail = json.dumps(details, ensure_ascii=False) if details else ""
    return clip(title, 512), clip(detail, 8192)


def permission(params, prior, child):
    tool = params["toolCall"]
    title, detail = describe(tool, prior, child)
    reviewable = (
        len(title) <= 512
        and len(detail) <= 8192
        and (title != reference(tool) or detail)
    )
    # OpenCode may supply just the child name as the tool's title.
    if child and (not child.id or not detail):
        reviewable = False
    options = []
    # Never manufacture an allow option or silently make it permanent. If a
    # proposal won't fit, require review in the agent instead of allowing blind.
    seen = set()
    for opt in params["options"]:
        kind, key = opt["kind"], opt["optionId"]
        if key in seen or not isinstance(key, str) or len(key) > 512:
            raise ValueError
        seen.add(key)
        if kind == "reject_once" or (kind == "allow_once" and reviewable):
            options.append({"id": key, "name": clip(opt["name"], 160), "kind": kind})
    return {
        **attribution(child),
        "title": title,
        "detail": detail,
        "options": options[:8],
    }


class History:
    def __init__(self):
        self.messages = deque()
        self.truncated = False
        self.tools = {}
        self.stream = None
        self.stream_child = None
        self.plans = {}
        self.plans_truncated = self.incomplete_progress = False

    def plan(self, update, child, *, active=False):
        # v1's original plan is one anonymous checklist. Identified updates
        # replace exactly one plan, even when its type changes.
        kind = update["sessionUpdate"]
        data = update.get("plan") if kind == "plan_update" else update
        if not isinstance(data, dict):
            return False
        name = None
        if kind != "plan":
            name = data.get("planId")
            if not isinstance(name, str) or not 0 < len(name) <= 512:
                return False
        key = (child.id if child else None, name)
        view = (
            {}
            if kind == "plan_removed"
            else plan_view(data, "items" if kind == "plan" else data.get("type"))
        )
        if view is None:
            return False
        if not view:
            removed = self.plans.pop(key, None)
            if not self.plans:
                self.plans_truncated = False
            return removed is not None
        view.update(active=active, **attribution(child))
        if self.plans.get(key) == view:
            return False
        # Keep child churn from evicting root plans. Prefer a historical
        # plan over an active one when making room within either group.
        if key not in self.plans:
            group = [k for k in self.plans if (k[0] is None) == (child is None)]
            if len(group) >= 4:
                oldest = min(group, key=lambda k: self.plans[k]["active"])
                dropped = self.plans.pop(oldest)
                self.plans_truncated = True
                if not child and dropped["active"] and dropped["type"] == "items":
                    self.incomplete_progress = True
        self.plans[key] = view
        return True

    def progress(self):
        if self.incomplete_progress:
            return {}
        done = total = 0
        for plan in self.plans.values():
            if not plan["active"] or "child" in plan or plan["type"] != "items":
                continue
            if plan.get("truncated"):
                return {}
            total += len(plan["entries"])
            done += sum(e["status"] == "completed" for e in plan["entries"])
        return {"plan_done": done, "plan_total": total} if total else {}

    def append(self, kind, text, **data):
        item = {"kind": kind, "text": text, **data}
        self.messages.append(item)
        self.trim()
        return item

    def trim(self):
        available = 128 << 10
        for count, item in enumerate(reversed(self.messages)):
            length = len(item["text"]) + len(item.get("detail", ""))
            if count >= 256 or length > available:
                # Keep the tail of a long answer when a short status line
                # follows it. Never make a proposal or report partial.
                if count < 256 and available and item["kind"] in ("user", "agent"):
                    item["text"] = item["text"][-available:]
                    count += 1
                    self.truncated = True
                # Keep outstanding reviews across a long stream, still within
                # 256 rows. The host reserves a bounded number before dispatch.
                pinned = []
                while (
                    len(self.messages) > count or len(self.messages) + len(pinned) > 256
                ):
                    old = self.messages.popleft()
                    if old["kind"] in (
                        "report",
                        "delegate",
                        "report_issue",
                    ) and old.get("status") in (
                        "received",
                        "running",
                        "queued",
                        "unread",
                    ):
                        pinned.append(old)
                    else:
                        self.truncated = True
                self.messages.extendleft(reversed(pinned))
                return True
            available -= length
        return False

    def chunk(self, text, kind="agent", child=None):
        if not isinstance(text, str):
            raise TypeError("Expected text in ACP update")
        if (
            self.messages
            and self.messages[-1] is self.stream
            and self.stream["kind"] == kind
            and self.stream_child == child
        ):
            self.messages[-1]["text"] += text
            # Only this path can preserve the complete previous transcript.
            return not self.trim()
        self.stream_child = child
        self.stream = self.append(kind, text, **attribution(child))
        return False

    def tool(self, update, child=None):
        ref = (child.id if child else None, reference(update))
        if ref not in self.tools:
            if len(self.tools) >= 256:
                self.tools.pop(next(iter(self.tools)))
            self.tools[ref] = self.append(
                "tool", "", status="pending", **attribution(child)
            )
        item = self.tools[ref]
        item["text"], item["detail"] = describe(update, item, child)
        if update.get("status") in ("pending", "in_progress", "completed", "failed"):
            item["status"] = update["status"]
        self.trim()

    def permission(self, params):
        # ACP permits a permission request to contain only the tool ID.
        tool = params["toolCall"]
        child = child_session(tool)
        ref = (child.id if child else None, reference(tool))
        return permission(params, self.tools.get(ref, {}), child)

    def finish_turn(self, unfinished="cancelled", child=None):
        # A queued report can start a new turn without an intervening user
        # message. Keep the answers distinct even when both end in text.
        if not child:
            self.stream = self.stream_child = None
            self.incomplete_progress = False
            for plan in self.plans.values():
                plan["active"] = False
        for ref, item in list(self.tools.items()):
            if child and ref[0] != child.id:
                continue
            if item["status"] in ("pending", "in_progress"):
                item["status"] = unfinished
            del self.tools[ref]
