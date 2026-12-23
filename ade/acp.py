"""One ACP v1 root session or history lookup per stdio connection.

Only one outgoing request can be pending. A permission request in the other
direction must not block reading updates, cancellation or another request.
"""

import asyncio
import json
import os
import secrets
import shutil
import signal
import sys
from pathlib import Path

from ade.acp_history import PLAN_EVENTS, History, child_session
from ade.settings import child_environment


class ProtocolError(Exception):
    pass


class WorkingDirectory:
    """A running process keeps its old cwd after a rename. Pin it for comparison."""

    def __init__(self, path):
        self.path = path
        try:
            self.fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            raise ProtocolError("cwd_changed") from None

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def current(self):
        if self.fd is None:
            return False
        try:
            return os.path.samestat(
                os.fstat(self.fd), os.stat(self.path, follow_symlinks=False)
            )
        except OSError:
            return False

    def check(self):
        if not self.current():
            raise ProtocolError("cwd_changed")


class Connection:
    def __init__(self, argv, directory):
        self.argv, self.directory = argv, directory
        self.cwd = directory.path
        self.process = self.session = self.pending = None
        self.seq = 0

    async def start(self):
        # Resolve the profile on the host before changing to the user's
        # selected project. Relative PATH entries must not select a
        # different executable in that project.
        env = child_environment()
        executable = shutil.which(self.argv[0], path=env.get("PATH"))
        if not executable:
            raise FileNotFoundError
        self.directory.check()
        self.process = await asyncio.create_subprocess_exec(
            os.path.abspath(executable),
            *self.argv[1:],
            # Linux resolves chdir before exec closes the non-inheritable
            # descriptor. ACP itself always sees the canonical path.
            cwd=f"/proc/self/fd/{self.directory.fd}",
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=4 << 20,
            start_new_session=True,
        )

    def send(self, **fields):
        writer = self.process.stdin
        if writer.is_closing():
            raise ConnectionError("disconnected")
        writer.write(json.dumps({"jsonrpc": "2.0", **fields}).encode() + b"\n")

    def request(self, method, **params):
        assert self.pending is None
        self.seq += 1
        self.send(id=self.seq, method=method, params=params)
        self.pending = self.seq

    def permission(self, number, option):
        outcome = {"outcome": "cancelled"}
        if option is not None:
            outcome = {"outcome": "selected", "optionId": option}
        self.send(id=number, result={"outcome": outcome})

    async def response(self, listener=None):
        while True:
            await self.process.stdin.drain()
            line = await self.process.stdout.readline()
            if not line:
                raise ConnectionError("disconnected")
            msg = json.loads(line)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ProtocolError("protocol_error")
            number = msg.get("id")
            if "method" not in msg:
                if type(number) is not int or number != self.pending:
                    raise ProtocolError("protocol_error")
                self.pending = None
                if "error" in msg:
                    if msg["error"].get("code") == -32000:
                        raise ProtocolError("auth_required")
                    return None
                if not isinstance(msg.get("result"), dict):
                    raise ProtocolError("protocol_error")
                return msg["result"]

            params = msg.get("params", {})
            same = listener and self.session and params.get("sessionId") == self.session
            if "id" in msg:
                if type(number) not in (int, str):
                    raise ProtocolError("protocol_error")
                if same and msg["method"] == "session/request_permission":
                    listener.request_permission(number, params)
                else:
                    # No fs or terminal capabilities. Never execute an agent's
                    # request in the host on the strength of its method name.
                    self.send(
                        id=number, error={"code": -32601, "message": "Unsupported"}
                    )
            elif same and msg["method"] == "session/update":
                listener.update(params["update"])

    async def initialize(self, *, recovery=False):
        self.request(
            "initialize",
            protocolVersion=1,
            clientCapabilities={"plan": {}},
            clientInfo={"name": "ade-host", "version": "1"},
        )
        hello = await self.response()
        if not hello or hello.get("protocolVersion") != 1:
            raise ProtocolError("unsupported")
        if recovery:
            caps = hello.get("agentCapabilities") or {}
            sessions = caps.get("sessionCapabilities") or {}
            if caps.get("loadSession") is not True or not isinstance(
                sessions.get("list"), dict
            ):
                raise ProtocolError("history_unsupported")

    async def cleanup(self):
        # Closing stdin is ACP's normal stop signal. An adapter may exit while
        # a helper remains in its process group with a separate set of pipes.
        proc = self.process
        proc.stdin.close()
        for sig in (None, signal.SIGTERM, signal.SIGKILL):
            try:
                if sig:
                    os.killpg(proc.pid, sig)
                async with asyncio.timeout(0.5):
                    # asyncio pauses the pipe if there is unread output.
                    # Waiting for the process alone can then hang at exit.
                    while await proc.stdout.read(65536):
                        pass
                    await proc.wait()
                os.killpg(proc.pid, 0)
                if sig == signal.SIGTERM:
                    await asyncio.sleep(0.2)
            except ProcessLookupError:
                return
            except TimeoutError:
                continue


class Replay:
    """Build a bounded, inert transcript until session/load succeeds."""

    def __init__(self, client):
        self.client = client
        self.history = History()

    def request_permission(self, number, params):
        self.client.permission(number, None)

    def update(self, update):
        child = child_session(update)
        if child and not child.id:
            return
        kind = update.get("sessionUpdate")
        if kind in PLAN_EVENTS:
            self.history.plan(update, child)
        elif kind in ("user_message_chunk", "agent_message_chunk"):
            content = update["content"]
            if content.get("type") != "text":
                return
            role = "user" if kind == "user_message_chunk" else "agent"
            if role == "user" and self.history.tools:
                # Tool IDs may be reused on later turns. A new user
                # message separates turns, even during a single replay.
                self.history.finish_turn("interrupted", child)
            self.history.chunk(content["text"], role, child)
        elif kind in ("tool_call", "tool_call_update"):
            # Keep the outcome without importing raw historical parameters
            # or executable proposals from another client.
            self.history.tool(
                {
                    key: update[key]
                    for key in ("toolCallId", "title", "status")
                    if key in update
                },
                child,
            )


class Client(Connection):
    def __init__(self, agent, argv, socket, session=None):
        super().__init__(argv, WorkingDirectory(agent.cwd))
        self.agent = agent
        self.socket = socket
        self.route = secrets.token_urlsafe(24)
        # Reserve a session before the first await, including during startup.
        self.session = session
        self.closed = False
        self.task = asyncio.create_task(self.run())
        self.task.add_done_callback(lambda _: self.directory.close())

    def stop(self):
        if not self.closed:
            self.closed = True
            # Let create_subprocess_exec finish so cleanup owns any new child.
            if self.process:
                self.task.cancel()

    def prompt(self, blocks):
        self.request("session/prompt", sessionId=self.session, prompt=blocks)

    def cancel(self):
        self.send(method="session/cancel", params={"sessionId": self.session})

    async def open_session(self):
        await self.initialize(recovery=self.session is not None)
        self.directory.check()
        tools = {
            "name": "ade",
            "command": sys.executable,
            "args": [
                "-I",
                str(Path(__file__).with_name("acp_delegate.py").resolve()),
                str(self.socket),
                self.route,
            ],
            "env": [],
        }
        if self.session is not None:
            self.request(
                "session/load", sessionId=self.session, cwd=self.cwd, mcpServers=[tools]
            )
            replay = Replay(self)
            if await self.response(replay) is None:
                raise ProtocolError("history_unavailable")
            replay.history.finish_turn("interrupted")
            replay.history.append("status", "restored")
            self.agent.history = replay.history
            return
        self.request("session/new", cwd=self.cwd, mcpServers=[tools])
        result = await self.response()
        session = (result or {}).get("sessionId")
        if not isinstance(session, str) or not 0 < len(session) <= 4096:
            raise ProtocolError("launch_failed")
        self.session = session

    async def run(self):
        if self.closed:
            return
        try:
            await self.start()
            if self.closed:
                return
            async with asyncio.timeout(30):
                await self.open_session()
            self.directory.check()
            self.agent.ready()
            while True:
                answer = await self.response(self.agent)
                self.agent.finished(answer)
        except TimeoutError:
            self.agent.failed("startup_timeout")
        except ProtocolError as exc:
            self.agent.failed(str(exc))
        except OSError:
            self.agent.failed("disconnected" if self.process else "launch_failed")
        except (ValueError, RecursionError, AttributeError, KeyError, TypeError):
            self.agent.failed("protocol_error")
        finally:
            self.closed = True
            if self.process:
                await self.cleanup()
