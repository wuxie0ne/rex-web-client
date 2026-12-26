"""Manual adapter interoperability check for the offline sandbox in docs/agents.md."""

import asyncio
import json
import os
import socket
import sys
import uuid
from pathlib import Path

from aiohttp import ClientSession, UnixConnector, web
from aiohttp.test_utils import TestServer

ANSWER = "ADE isolated stream ✅"
TASK = "Offline review"


class Provider:
    """Return scripted chat completions to the real OpenCode adapter on loopback."""

    requested = False

    async def complete(self, request):
        data = await request.json()
        assert data["model"] == "fixture" and data["stream"]
        stream = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await stream.prepare(request)

        async def send(delta, stop=None):
            payload = {
                "id": "chatcmpl-fixture",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "fixture",
                "choices": [{"index": 0, "delta": delta, "finish_reason": stop}],
            }
            await stream.write(f"data: {json.dumps(payload)}\n\n".encode())

        tools = [t["function"]["name"] for t in data.get("tools", [])]
        if (
            not self.requested
            and "ade_delegate" in tools
            and "Review through a peer" in json.dumps(data["messages"])
        ):
            self.requested = True
            call = {
                "index": 0,
                "id": "call-ade",
                "type": "function",
                "function": {
                    "name": "ade_delegate",
                    "arguments": json.dumps({"turn": 3, "task": TASK}),
                },
            }
            await send({"role": "assistant", "tool_calls": [call]})
            await send({}, "tool_calls")
        else:
            await send({"role": "assistant", "content": ANSWER[:4]})
            await send({"content": ANSWER[4:]})
            await send({}, "stop")
        await stream.write(b"data: [DONE]\n\n")
        return stream


async def exercise(client):
    async def post(action, **data):
        body = dict(action=action, key=uuid.uuid4().hex, **data)
        async with client.post("/v1/agents", json=body) as reply:
            assert reply.status == 200, reply.status
            return (await reply.json())["id"]

    async def wait(agent, turn, state="idle"):
        query = {"id": agent}
        async with asyncio.timeout(40):
            while True:
                async with client.get("/v1/agents", params=query) as response:
                    snapshot = await response.json()
                row = next(a for a in snapshot["agents"] if a["id"] == agent)
                if row["state"] == state and row["turn"] == turn:
                    return snapshot["detail"]["messages"]
                assert row["state"] not in ("waiting", "ended", "failed"), row["error"]
                query["since"] = str(snapshot["revision"])

    adapter = await post("create", profile="Codex", cwd="/work")
    await wait(adapter, 0, "failed")
    async with client.get("/v1/agents") as reply:
        assert (await reply.json())["agents"][0]["error"] == "auth_required"
    print("Codex ACP reported authentication required")
    lead = await post("create", profile="OpenCode", cwd="/work")
    worker = await post("create", profile="Echo", cwd="/work")
    for agent in (lead, worker):
        await wait(agent, 0)
        for turn, prompt in enumerate(("Hello ✅", "ACP 中文")):
            await post("prompt", id=agent, turn=turn, text=prompt)
            messages = await wait(agent, turn + 1)
            assert messages[-1] == {
                "kind": "agent",
                "text": ANSWER if agent == lead else prompt,
            }
    print("OpenCode and the Python SDK echo agent each completed two prompts")
    await post(
        "prompt",
        id=lead,
        turn=2,
        target=worker,
        target_turn=2,
        text="Review through a peer",
    )
    messages = await wait(lead, 4)
    assert [m["text"] for m in messages if m["kind"] == "report"] == [TASK]
    assert any(m["kind"] == "tool" and m["status"] == "completed" for m in messages)
    await wait(worker, 3)
    print("One MCP delegation and one automatic report completed")
    await post("end", id=lead, turn=4)
    await post("end", id=worker, turn=3)


def configure(local):
    config = {
        "model": "probe/fixture",
        "small_model": "probe/fixture",
        "enabled_providers": ["probe"],
        "provider": {
            "probe": {
                "npm": "@ai-sdk/openai-compatible",
                "options": {
                    "baseURL": str(local.make_url("/v1")),
                    "apiKey": "dummy",
                },
                "models": {"fixture": {"name": "Fixture"}},
            }
        },
    }
    with Path("/work/opencode.json").open("x") as out:
        json.dump(config, out)


async def main():
    if socket.if_nameindex() != [(1, "lo")] or os.environ.get("HOME") != "/home/test":
        raise SystemExit("Use the disposable offline sandbox in docs/agents.md")
    provider = web.Application()
    provider.router.add_post("/v1/chat/completions", Provider().complete)
    async with TestServer(provider, host="127.0.0.1") as local:
        configure(local)
        profiles = {
            "OpenCode": ["opencode", "acp"],
            "Codex": ["codex-acp"],
            "Echo": [sys.executable, "-I", "/sample/echo_agent.py"],
        }
        state = Path("/state/host")
        config = Path("/state/host.json")
        config.write_text(
            json.dumps(
                {
                    "state_dir": str(state),
                    "hc_socket": "/state/unused",
                    "agent_profiles": profiles,
                }
            )
        )
        proc = await asyncio.create_subprocess_exec(
            "/ade-server", "serve", "--config", str(config)
        )
        try:
            sock = state / "host.sock"
            async with asyncio.timeout(10):
                while not sock.is_socket():
                    if proc.returncode is not None:
                        raise RuntimeError("Sandbox server failed to start")
                    await asyncio.sleep(0.05)
            async with ClientSession(
                "http://localhost", connector=UnixConnector(sock)
            ) as client:
                await exercise(client)
        finally:
            if proc.returncode is None:
                proc.terminate()
            await proc.wait()


if __name__ == "__main__":
    asyncio.run(main())
