"""Offline ACP v1 subprocess for host and browser tests. Needs no user config."""

import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

HELPER = """
import signal
from pathlib import Path
signal.signal(signal.SIGTERM, lambda *args: Path("stopped").touch())
signal.alarm(5)
print("ready", flush=True)
signal.pause()
"""

CHILD = {
    "opencode/child-session": {
        "id": "private-child",
        "parentID": "s",
        "depth": 1,
        "title": "Reviewer",
    }
}


def rpc(**fields):
    return json.dumps({"jsonrpc": "2.0", **fields})


def emit(**fields):
    print(rpc(**fields), flush=True)


def update(event, **values):
    emit(
        method="session/update",
        params={"sessionId": "s", "update": {"sessionUpdate": event, **values}},
    )


def say(text):
    update("agent_message_chunk", content={"type": "text", "text": text})


def mcp(server, turn, text):
    # Keep this test fixture from becoming an arbitrary subprocess launcher.
    assert Path(server["command"]).samefile(f"/proc/{os.getppid()}/exe")
    assert len(server["args"]) == 3 and server["args"][0] == "acp-delegate"
    payload = {"name": "delegate", "arguments": {"turn": turn, "task": text}}
    commands = [
        rpc(id=1, method="initialize", params={"protocolVersion": "2025-11-25"}),
        rpc(method="notifications/initialized"),
        rpc(id=2, method="tools/list"),
        rpc(id=3, method="tools/call", params=payload),
        rpc(id=4, method="tools/call", params=payload),
    ]
    result = subprocess.run(
        [server["command"], *server["args"]],
        input="\n".join(commands) + "\n",
        capture_output=True,
        timeout=10,
        text=True,
        check=True,
    )
    hello, tools, first, second = map(json.loads, result.stdout.splitlines())
    assert hello["result"]["capabilities"] == {"tools": {}}
    assert tools["result"]["tools"][0]["name"] == "delegate"
    assert second["result"]["isError"]
    return "Denied" if first["result"].get("isError") else "Delegated"


def main():
    servers = []
    prompt = permission = None
    for line in sys.stdin:
        msg = json.loads(line)
        assert msg["jsonrpc"] == "2.0"
        method, params = msg.get("method"), msg.get("params")
        if method == "initialize":
            assert params["protocolVersion"] == 1
            caps = params["clientCapabilities"]
            version = 2 if "unsupported" in sys.argv else 1
            emit(
                id=msg["id"],
                result={"protocolVersion": version, "agentCapabilities": {}},
            )
        elif method == "session/new":
            assert params["cwd"] == os.getcwd()
            servers = params["mcpServers"]
            if "tree" in sys.argv:
                # This child has independent pipes and outlives the adapter.
                helper = subprocess.Popen(
                    [sys.executable, "-I", "-c", HELPER],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                )
                assert helper.stdout.readline() == b"ready\n"
            if "auth" in sys.argv:
                emit(id=msg["id"], error={"code": -32000, "message": "auth required"})
            else:
                emit(id=msg["id"], result={"sessionId": "s"})
        elif method == "session/prompt":
            assert params["sessionId"] == "s" and prompt is None
            prompt = msg["id"]
            blocks = params["prompt"]
            text = blocks[0]["text"]
            if text.startswith("Review only the committed changes"):
                while (Path.cwd().parent / "hold-workers").exists():
                    time.sleep(0.01)
            if text in ("wait", "ignore cancel"):
                say("Waiting")
                continue
            if text == "exit":
                return
            if text == "reject":
                emit(id=prompt, error={"code": -32602, "message": "private error"})
                prompt = None
                continue
            if text == "clear plan":
                update("plan", entries=[])
            if text in (
                "permission",
                "permission child",
                "permission plan",
                "permission large",
                "permission delegate",
                "permission diff",
                "permission extra",
            ):
                tool = {"toolCallId": "x", "title": "Write file", "kind": "edit"}
                tool["rawInput"] = {"path": "./example.txt", "text": "hello"}
                if text == "permission child":
                    say("Checking review\n")
                    update(
                        "agent_message_chunk",
                        content={"type": "text", "text": "Child analysis"},
                        _meta=CHILD,
                    )
                    tool.update(
                        toolCallId="private-child:x",
                        title="Reviewer: Write file",
                        _meta=CHILD,
                    )
                    tool["rawInput"]["path"] = "./child.txt"
                if text == "permission plan":
                    assert caps.get("plan") == {}
                    entries = [
                        {
                            "content": "Review code",
                            "status": "completed",
                            "priority": "high",
                        },
                        {
                            "content": "Check tests",
                            "status": "in_progress",
                            "priority": "medium",
                        },
                    ]
                    update("plan", entries=entries)
                    update(
                        "plan_update",
                        _meta=CHILD,
                        plan={
                            "type": "markdown",
                            "planId": "private-plan",
                            "path": "/private-file",
                            "content": "## Notes\n<img src=x> Review cases",
                        },
                    )
                if text == "permission large":
                    tool["rawInput"]["text"] = "x" * 9000
                if text == "permission diff":
                    del tool["rawInput"]
                    tool["content"] = [
                        {
                            "type": "diff",
                            "path": "guide.md",
                            "oldText": "hello",
                            "newText": "<img src=x>\nnew line",
                        }
                    ]
                if text == "permission extra":
                    tool["rawInput"]["replaceAll"] = True
                update("tool_call", **tool, status="pending")
                request = {k: tool[k] for k in ("toolCallId", "_meta") if k in tool}
                options = [
                    {"kind": "allow_once", "optionId": "yes", "name": "Allow once"},
                    {"kind": "reject_once", "optionId": "no", "name": "Reject once"},
                    {"kind": "allow_always", "optionId": "all", "name": "Always"},
                ]
                permission = "confirm"
                emit(
                    id=permission,
                    method="session/request_permission",
                    params={
                        "sessionId": "s",
                        "toolCall": request,
                        "options": options,
                    },
                )
                continue
            if text == "empty report":
                say("   ")
            elif text == "mixed report":
                say("fragment")
                update("agent_message_chunk", content={"type": "image"})
            elif text.startswith("delegate "):
                turn = json.loads(blocks[-1]["text"])["turn"] if len(blocks) > 1 else 0
                say(mcp(servers[0], turn, text.removeprefix("delegate ")))
            elif text == "malformed":
                say({"wrong": 1})
            elif text == "stream probe":
                say(random.Random(1).randbytes(12000).hex())
                for _ in range(24):
                    time.sleep(0.1)
                    say("中文🧭")
            elif text == "large":
                say("x" * 150000)
            else:
                say("Echo: ")
                say(text)
            emit(id=prompt, result={"stopReason": "end_turn"})
            prompt = None
        elif method == "session/cancel":
            assert params["sessionId"] == "s"
            if text == "ignore cancel":
                continue
            if permission is None:
                emit(id=prompt, result={"stopReason": "cancelled"})
                prompt = None
        elif method is None and msg["id"] == permission:
            permission = None
            outcome = msg["result"]["outcome"]
            if outcome["outcome"] == "cancelled":
                emit(id=prompt, result={"stopReason": "cancelled"})
            else:
                assert outcome["outcome"] == "selected"
                allow = outcome["optionId"] == "yes"
                update("tool_call_update", **request, status="completed")
                if text == "permission plan":
                    update("plan_removed", _meta=CHILD, planId="private-plan")
                    if allow:
                        entries[-1]["status"] = "completed"
                        update("plan", entries=entries)
                if text == "permission child":
                    say("Review allowed" if allow else "Review rejected")
                elif allow and text == "permission delegate":
                    turn = json.loads(blocks[-1]["text"])["turn"]
                    say(mcp(servers[0], turn, "review"))
                else:
                    say("Allowed" if allow else "Rejected")
                emit(id=prompt, result={"stopReason": "end_turn"})
            prompt = None


if __name__ == "__main__":
    main()
