"""Offline ACP v1 history with two pages, replay and optional failure modes."""

import json
import os
import sys
from pathlib import Path

CWD = os.getcwd()
SESSION = "private-adapter-session"
EARLIER = "private-earlier-session"
CURSOR = "private-opaque-cursor"
MODE = sys.argv[1] if len(sys.argv) > 1 else ""


def emit(**fields):
    print(json.dumps({"jsonrpc": "2.0", **fields}), flush=True)


def update(session, event, **fields):
    emit(
        method="session/update",
        params={"sessionId": session, "update": dict(sessionUpdate=event, **fields)},
    )


def chunk(session, role, text):
    update(session, role + "_message_chunk", content={"type": "text", "text": text})


def listing(params):
    if MODE == "hang":
        Path("listing").touch()
        assert sys.stdin.readline() == ""
        Path("closed").touch()
        sys.exit()
    if MODE == "empty":
        return {"sessions": []}
    if MODE == "malformed":
        return {"sessions": "private-corrupt-data"}
    if "cursor" in params:
        assert params["cursor"] == CURSOR
        return {
            "sessions": [{"sessionId": EARLIER, "cwd": CWD, "title": "Earlier thread"}]
        }
    row = {
        "sessionId": SESSION,
        "title": "Saved review",
        "cwd": CWD,
        "updatedAt": "2026-12-20T09:30:00Z",
        "_meta": {"secret": "private-metadata"},
    }
    # Simulate providers that ignore the directory filter or return duplicates.
    return {
        "sessions": [
            dict(row, cwd=CWD + "/other", title="private-title", sessionId="outside"),
            {"sessionId": "orphan", "title": "private-orphan"},
            dict(
                row,
                title="private-child",
                sessionId="child",
                _meta={"opencode/child-session": {"id": "child", "parentID": SESSION}},
            ),
            row,
            dict(row, title="private-duplicate"),
        ],
        "nextCursor": CURSOR,
    }


def replay(session):
    chunk("another-session", "agent", "private-other-session")
    chunk(session, "user", "Check ")
    chunk(session, "user", "the patch")
    chunk(session, "agent_thought", "private-reasoning")
    update(
        session,
        "agent_message_chunk",
        content={"type": "image", "data": "private-media"},
    )
    update(
        session,
        "tool_call",
        toolCallId="tool",
        title="Read file",
        status="in_progress",
        rawInput={"path": "private-path"},
        rawOutput="private-data",
    )
    # An old request must never become a live approval on the new connection.
    emit(
        method="session/request_permission",
        id="old-request",
        params={"sessionId": session, "toolCall": {"toolCallId": "tool"}},
    )
    answer = json.loads(sys.stdin.readline())
    assert answer["id"] == "old-request"
    assert answer["result"] == {"outcome": {"outcome": "cancelled"}}
    update(session, "tool_call_update", toolCallId="tool", status="completed")
    chunk(session, "agent", "Checked ")
    chunk(session, "agent", "✓")
    if MODE == "long":
        chunk(session, "user", "More")
        update(
            session,
            "tool_call",
            toolCallId="tool",
            title="In progress",
            status="pending",
        )
        chunk(session, "user", "More again")
        update(
            session,
            "tool_call",
            toolCallId="tool",
            title="Last action",
            status="in_progress",
        )
    if MODE == "large":
        chunk(session, "agent", "x" * 160000 + "last line")


def main():
    session = None
    for line in sys.stdin:
        msg = json.loads(line)
        method, params = msg["method"], msg["params"]
        if MODE == "count":
            with Path("calls").open("a") as log:
                print(method, file=log)
        if method == "initialize":
            caps = {"loadSession": True, "sessionCapabilities": {"list": {}}}
            if MODE == "no-list":
                caps["sessionCapabilities"] = {"list": None}
            if MODE == "no-load" or MODE == "changed" and Path("changed").exists():
                caps["loadSession"] = False
            reply = {"protocolVersion": 1, "agentCapabilities": caps}
        elif method == "session/list":
            assert params["cwd"] == CWD and set(params) <= {"cwd", "cursor"}
            if MODE == "auth":
                emit(id=msg["id"], error={"code": -32000, "message": "private-auth"})
                continue
            reply = listing(params)
        elif method == "session/new":
            session = SESSION
            reply = {"sessionId": session}
        elif method == "session/load":
            assert params["cwd"] == CWD and params["mcpServers"][0]["name"] == "ade"
            session = params["sessionId"]
            assert session in (SESSION, EARLIER)
            replay(session)
            if MODE == "gone":
                emit(id=msg["id"], error={"code": -32002, "message": "private-gone"})
                continue
            reply = {}
        elif method == "session/prompt":
            assert session and params["sessionId"] == session
            chunk(session, "agent", "Echo: " + params["prompt"][0]["text"])
            reply = {"stopReason": "end_turn"}
        else:
            raise AssertionError("Unexpected method")
        emit(id=msg["id"], result=reply)


if __name__ == "__main__":
    main()
