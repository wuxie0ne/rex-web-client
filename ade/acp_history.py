"""A bounded text view of live ACP events. Ignore thoughts and embedded media."""

import json
from collections import deque
from typing import NamedTuple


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
                while len(self.messages) > count:
                    self.messages.popleft()
                break
            available -= length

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
            self.trim()
        else:
            self.stream_child = child
            self.stream = self.append(kind, text, **attribution(child))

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
        for ref, item in list(self.tools.items()):
            if child and ref[0] != child.id:
                continue
            if item["status"] in ("pending", "in_progress"):
                item["status"] = unfinished
            del self.tools[ref]
