"""Small stdio MCP server. Only the ADE host may decide who receives work."""

import json
import socket
import sys

TOOL = {
    "name": "delegate",
    "description": (
        "Dispatch one task to the peer the user selected for this turn. "
        "Use only on a turn with an ADE delegation grant. The result arrives "
        "as a separate report. Do not wait or retry."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "task": {"type": "string", "description": "Question for the peer."},
            "turn": {"type": "integer", "description": "Turn in the delegation grant."},
        },
        "required": ["task", "turn"],
        "additionalProperties": False,
    },
}
SERVER = {"name": "ade", "version": "1"}
MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def dispatch(params):
    args = params.get("arguments")
    if params.get("name") != TOOL["name"] or not isinstance(args, dict):
        return "Invalid tool request."
    if set(args) != {"turn", "task"}:
        return "Provide a turn and task."
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(sys.argv[1])
        message = json.dumps({"route": sys.argv[2], **args}, ensure_ascii=False)
        sock.sendall(message.encode() + b"\n")
        if sock.recv(1) != b"1":
            return "This turn has no available delegation grant or the peer changed."


def handle(method, params):
    if method == "initialize":
        version = params.get("protocolVersion")
        return {
            "protocolVersion": version if version in LEGACY else LEGACY[0],
            "serverInfo": SERVER,
            "capabilities": {"tools": {}},
        }
    if method == "server/discover":
        return {
            "supportedVersions": [MODERN, *LEGACY],
            "capabilities": {"tools": {}},
            "_meta": {"io.modelcontextprotocol/serverInfo": SERVER},
            "ttlMs": 0,
            "cacheScope": "private",
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        try:
            reason = dispatch(params)
        except OSError:
            reason = "Delivery unconfirmed. Do not send again."
        return {
            "content": [{"type": "text", "text": reason or "Delegated."}],
            "isError": bool(reason),
        }


def main():
    for line in sys.stdin:
        req = json.loads(line)
        if "id" not in req:
            continue
        result = handle(req["method"], req.get("params", {}))
        response = {"jsonrpc": "2.0", "id": req["id"]}
        if result is not None:
            response["result"] = result
        else:
            response["error"] = {"code": -32601, "message": "Unsupported"}
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
