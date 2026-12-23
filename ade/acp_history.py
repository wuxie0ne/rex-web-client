"""A bounded text view of live ACP events. Ignore thoughts and embedded media."""

import json
from collections import deque


def clip(value, limit):
    if not isinstance(value, str):
        raise TypeError("Expected ACP text")
    return value if len(value) <= limit else value[:limit] + "…"


def reference(tool):
    ref = tool["toolCallId"]
    if not isinstance(ref, str) or not 0 < len(ref) <= 512:
        raise ValueError("Invalid tool ID")
    return ref


def describe(tool, prior):
    """Render only action details, without resolving links or executing content."""
    title = tool.get("title") or prior.get("text") or reference(tool)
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


def permission(params, prior):
    tool = params["toolCall"]
    title, detail = describe(tool, prior)
    reviewable = (
        len(title) <= 512
        and len(detail) <= 8192
        and (title != reference(tool) or detail)
    )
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

    def chunk(self, text, kind="agent"):
        if not isinstance(text, str):
            raise TypeError("Expected text in ACP update")
        if (
            self.messages
            and self.messages[-1] is self.stream
            and self.stream["kind"] == kind
        ):
            self.messages[-1]["text"] += text
            self.trim()
        else:
            self.stream = self.append(kind, text)

    def tool(self, update):
        ref = reference(update)
        if ref not in self.tools:
            if len(self.tools) >= 256:
                self.tools.pop(next(iter(self.tools)))
            self.tools[ref] = self.append("tool", ref, status="pending")
        item = self.tools[ref]
        item["text"], item["detail"] = describe(update, item)
        if update.get("status") in ("pending", "in_progress", "completed", "failed"):
            item["status"] = update["status"]
        self.trim()

    def permission(self, params):
        # ACP permits a permission request to contain only the tool ID.
        ref = reference(params["toolCall"])
        return permission(params, self.tools.get(ref, {}))

    def finish_turn(self, unfinished="cancelled"):
        # A queued report can start a new turn without an intervening user
        # message. Keep the answers distinct even when both end in text.
        self.stream = None
        for item in self.tools.values():
            if item["status"] in ("pending", "in_progress"):
                item["status"] = unfinished
        self.tools.clear()
