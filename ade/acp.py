"""One ACP v1 root session on a dedicated stdio connection.

Only one outgoing request can be pending (initialize, session/new, or one
prompt). A permission request in the other direction must not block reading
updates, cancellation or another permission request.
"""

import asyncio
import json
import os
import secrets
import shutil
import signal
import sys
from pathlib import Path

from ade.settings import child_environment


class ProtocolError(Exception):
    pass


class Client:
    def __init__(self, agent, argv, socket):
        self.agent = agent
        self.argv = argv
        self.socket = socket
        self.route = secrets.token_urlsafe(24)
        self.process = self.session = self.pending = None
        self.seq = 0
        self.closed = False
        self.task = asyncio.create_task(self.run())

    def stop(self):
        if not self.closed:
            self.closed = True
            # Let create_subprocess_exec finish so cleanup owns any new child.
            if self.process:
                self.task.cancel()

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

    def prompt(self, blocks):
        self.request("session/prompt", sessionId=self.session, prompt=blocks)

    def cancel(self):
        self.send(method="session/cancel", params={"sessionId": self.session})

    def permission(self, number, option):
        outcome = {"outcome": "cancelled"}
        if option is not None:
            outcome = {"outcome": "selected", "optionId": option}
        self.send(id=number, result={"outcome": outcome})

    async def response(self):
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
            same = self.session and params.get("sessionId") == self.session
            if "id" in msg:
                if type(number) not in (int, str):
                    raise ProtocolError("protocol_error")
                if same and msg["method"] == "session/request_permission":
                    self.agent.request_permission(number, params)
                else:
                    # No fs or terminal capabilities. Never execute an agent's
                    # request in the host on the strength of its method name.
                    self.send(
                        id=number, error={"code": -32601, "message": "Unsupported"}
                    )
            elif same and msg["method"] == "session/update":
                self.agent.update(params["update"])

    async def initialize(self):
        self.request(
            "initialize",
            protocolVersion=1,
            clientCapabilities={},
            clientInfo={"name": "ade-host", "version": "1"},
        )
        hello = await self.response()
        if not hello or hello.get("protocolVersion") != 1:
            raise ProtocolError("unsupported")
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
        self.request("session/new", cwd=self.agent.cwd, mcpServers=[tools])
        result = await self.response()
        session = (result or {}).get("sessionId")
        if not isinstance(session, str) or not 0 < len(session) <= 4096:
            raise ProtocolError("launch_failed")
        self.session = session

    async def run(self):
        if self.closed:
            return
        try:
            # Resolve the profile on the host before changing to the user's
            # selected project. Relative PATH entries must not select a
            # different executable in that project.
            env = child_environment()
            executable = shutil.which(self.argv[0], path=env.get("PATH"))
            if not executable:
                raise FileNotFoundError
            self.process = await asyncio.create_subprocess_exec(
                os.path.abspath(executable),
                *self.argv[1:],
                cwd=self.agent.cwd,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=4 << 20,
                start_new_session=True,
            )
            if self.closed:
                return
            async with asyncio.timeout(30):
                await self.initialize()
            self.agent.ready()
            while True:
                answer = await self.response()
                self.agent.finished(answer)
        except TimeoutError:
            self.agent.failed("startup_timeout")
        except ProtocolError as exc:
            self.agent.failed(str(exc))
        except OSError:
            self.agent.failed("disconnected" if self.session else "launch_failed")
        except (ValueError, RecursionError, AttributeError, KeyError, TypeError):
            self.agent.failed("protocol_error")
        finally:
            self.closed = True
            if self.process:
                await self.cleanup()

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
