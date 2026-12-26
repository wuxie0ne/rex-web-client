"""Run the standalone distribution with a private home, core and no Tailscale."""

import asyncio
import json
import platform
import shutil
import sys
import tempfile
import unittest
import uuid
from contextlib import suppress
from pathlib import Path

from aiohttp import ClientConnectionError

from ade.endpoint import Endpoint
from tests.hc_client import HcClient


class HostBundle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        arch = {"aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
        source = Path("dist") / f"ade-server-linux-{arch}"
        if not source.exists():
            self.skipTest(
                "run mise run ade-bundle for the executable distribution test"
            )
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        binary = shutil.copyfile(source, root / "ade-server")
        binary.chmod(0o700)
        self.root = root
        self.binary = binary
        self.state = root / "state"
        self.env = {
            "ADE_HC_BIN": str(root / "missing"),
            "HOME": str(root),
            "XDG_RUNTIME_DIR": str(root),
            "XDG_STATE_HOME": str(root),
            "XDG_CONFIG_HOME": str(root),
            "SHELL": "/bin/sh",
            "PATH": str(root),
        }

        self.addAsyncCleanup(self.stop_core)

    async def stop_core(self):
        socket = self.state / "hc.sock"
        if socket.is_socket():
            with suppress(OSError, ConnectionError, ClientConnectionError):
                async with HcClient(socket) as hc:
                    await hc.call("server.stop")

    async def test_distribution(self):
        root, binary, env, state = self.root, self.binary, self.env, self.state
        config = root / "host.json"
        config.write_text(json.dumps({"state_dir": "state"}))

        async def run(*cmd):
            return await asyncio.create_subprocess_exec(
                binary,
                cmd[0],
                "--config",
                config.name,
                *cmd[1:],
                env=env,
                cwd=root,
                stdout=asyncio.subprocess.PIPE,
            )

        async def command(*cmd):
            proc = await run(*cmd)
            out, _ = await asyncio.wait_for(proc.communicate(), 10)
            self.assertEqual(proc.returncode, 0)
            return out.decode()

        local = Endpoint.from_config({"socket": str(state / "host.sock")})
        for attempt in range(2):
            if attempt:
                cached = next((state / "runtime").glob("*/ade-hc"))
                sentinel = root / "sentinel"
                sentinel.write_bytes(b"untouched")
                sentinel.chmod(0o700)
                cached.unlink()
                cached.symlink_to(sentinel)
            proc = await run("serve", "--remote")
            try:
                async with asyncio.timeout(10):
                    while True:
                        self.assertIsNone(proc.returncode)
                        try:
                            info = await local.request("info")
                        except (OSError, ConnectionError, ClientConnectionError):
                            await asyncio.sleep(0.05)
                        else:
                            break
                self.assertIn(
                    "Remote authentication OK", await command("doctor", "--remote")
                )
                if not attempt:
                    first = info
                    result = await command("pair", "--url", "https://build.example.com")
                    url, code = result.splitlines()[-1].split()
                    token = "Z" * 43
                    remote = Endpoint.from_config(
                        {"socket": str(state / "remote.sock")}
                    )
                    self.assertEqual(
                        await remote.request(
                            "pair", {"origin": url, "code": code, "token": token}
                        ),
                        {"paired": True},
                    )
                else:
                    self.assertFalse(cached.is_symlink())
                    self.assertEqual(sentinel.read_bytes(), b"untouched")
                    self.assertEqual(info["host_id"], first["host_id"])
                    self.assertNotEqual(info["instance_id"], first["instance_id"])
                    ident = (await command("devices")).strip()
                    self.assertEqual(len(ident), 16)
                    await command("revoke", ident)
                    self.assertEqual(await command("devices"), "")
            finally:
                if proc.returncode is None:
                    proc.terminate()
                await asyncio.wait_for(proc.wait(), 8)

    async def test_managed_service(self):
        root, binary, env, state = self.root, self.binary, self.env, self.state
        for tool in ("systemctl", "sudo", "loginctl", "tailscale"):
            path = root / tool
            path.write_text(f"#!{sys.executable}\n" + FAKE_MANAGER)
            path.chmod(0o700)
        config = root / ".config/ade-server/host.json"
        config.parent.mkdir(parents=True)
        config.write_text(
            json.dumps(
                {
                    "state_dir": str(state),
                    "agent_profiles": {
                        "Echo": [
                            sys.executable,
                            "-I",
                            str(Path("tests/fake_acp.py").absolute()),
                        ]
                    },
                }
            )
        )

        async def run(*cmd, exe=binary, fail=False):
            proc = await asyncio.create_subprocess_exec(
                exe,
                *cmd,
                cwd=root,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(proc.communicate(), 60)
            self.assertEqual(proc.returncode != 0, fail, err.decode())
            return err.decode() if fail else out.decode()

        self.addAsyncCleanup(
            run,
            "--user",
            "disable",
            "--now",
            "ade-server.service",
            exe=root / "systemctl",
        )
        unit = root / "systemd/user/ade-server.service"
        entry = root / ".local/bin/ade-server"
        release = root / ".local/share/ade-server"
        current = release / "current"
        previous = release / "previous"
        await run("install", "--url", "http://example.com", fail=True)
        self.assertFalse(unit.exists())
        entry.parent.mkdir(parents=True)
        entry.write_text("other command")
        await run("install", fail=True)
        self.assertEqual(entry.read_text(), "other command")
        entry.unlink()
        (root / "fail").touch()
        await run("install", fail=True)
        self.assertFalse(unit.exists())
        self.assertFalse(entry.is_symlink())
        self.assertFalse(current.is_symlink())
        self.assertIn(
            "https://node.example.ts.net:8443", await run("install", "--tailscale")
        )
        self.assertIn(
            "ExecStart=%h/.local/bin/ade-server serve --remote", unit.read_text()
        )
        first = current.resolve()
        local = Endpoint.from_config({"socket": str(state / "host.sock")})
        info = await local.request("info")
        await run("pair", "--tailscale")
        serve = root / "serve.json"
        serve.write_text('{"TCP":{"8443":{"HTTPS":true}}}')
        self.assertIn("already in use", await run("pair", "--tailscale", fail=True))
        self.assertEqual((root / "calls").read_text(), "1")
        serve.unlink()
        sock = state / "remote.sock"
        real = sock.rename(state / "saved.sock")

        async def reject(reader, writer):
            writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
            with suppress(ConnectionError):
                await writer.drain()
            writer.close()

        try:
            async with await asyncio.start_unix_server(reject, path=sock):
                sock.chmod(0o600)
                self.assertIn(
                    "different processes", await run("pair", "--tailscale", fail=True)
                )
                self.assertEqual((root / "calls").read_text(), "1")
        finally:
            real.rename(sock)
        candidate = shutil.copy2(binary, root / "candidate")
        with candidate.open("ab") as output:
            output.write(b"new release")
        agent = await local.request(
            "agents",
            {
                "action": "create",
                "profile": "Echo",
                "cwd": str(root),
                "name": "Echo",
                "key": uuid.uuid4().hex,
            },
        )
        self.assertIn(
            "agent conversations", await run("update", exe=candidate, fail=True)
        )
        self.assertEqual(info, await local.request("info"))
        for action in ("end", "remove"):
            await local.request(
                "agents",
                {
                    "action": action,
                    "turn": 0,
                    "id": agent["id"],
                    "key": uuid.uuid4().hex,
                },
            )
        (root / "fail").touch()
        self.assertIn(
            "previous server restored", await run("update", exe=candidate, fail=True)
        )
        self.assertEqual(current.resolve(), first)
        await run("update", exe=candidate)
        second = current.resolve()
        self.assertNotEqual(first, second)
        self.assertEqual(previous.resolve(), first)
        new = await local.request("info")
        self.assertEqual(info["host_id"], new["host_id"])
        self.assertNotEqual(info["instance_id"], new["instance_id"])
        await run(
            "--user", "disable", "--now", "ade-server.service", exe=root / "systemctl"
        )
        await run("rollback", exe=entry)
        self.assertEqual(current.resolve(), first)
        self.assertEqual(previous.resolve(), second)
        self.assertEqual((await local.request("info"))["host_id"], info["host_id"])
        await run("uninstall", exe=entry)
        self.assertFalse(unit.exists())
        self.assertFalse(entry.is_symlink())
        self.assertEqual((state / "host.id").read_text(), info["host_id"])


# No host programs on PATH. Only signal a child running a private release.
FAKE_MANAGER = r"""
import json, os, signal, subprocess, sys, time
from pathlib import Path
root=Path.home()
tool=Path(sys.argv[0]).name
args=sys.argv[1:]
serve=root/"serve.json"
if tool=="loginctl":
    print("no")
elif tool=="tailscale":
    if args==["status","--json"]:
        print('{"BackendState":"Running","Self":{"DNSName":"node.example.ts.net."},"CertDomains":["node.example.ts.net"]}')
    else:
        assert args==["serve","status","--json"]
        print(serve.read_text() if serve.exists() else "{}")
elif tool=="sudo":
    assert args==["tailscale","serve","--bg","--https=8443","unix:"+str(root/"state/remote.sock")]
    with (root/"calls").open("a") as f:
        f.write("1")
    serve.write_text(json.dumps({"TCP":{"8443":{"HTTPS":True}},"Web":{"node.example.ts.net:8443":{"Handlers":{"/":{"Proxy":args[-1]}}}}}))
else:
    assert tool=="systemctl" and args[0]=="--user"
    op=args[1]
    p=root/"pid"
    pid=int(p.read_text()) if p.exists() else 0
    if op=="show":
        unit=root/"systemd/user"/args[2]
        if not unit.exists():
            print("LoadState=not-found")
        else:
            print("LoadState=loaded\nFragmentPath="+str(unit)+"\nDropInPaths=")
            print("MainPID="+str(pid))
            print("ActiveState="+("active" if pid else "inactive"))
    elif op!="daemon-reload":
        assert op in ("enable","disable","restart")
        if pid:
            exe=Path(f"/proc/{pid}/exe")
            if exe.exists():
                assert exe.resolve().is_relative_to(root)
                os.kill(pid,signal.SIGTERM)
                for _ in range(300):
                    if not exe.exists():
                        break
                    time.sleep(.01)
                assert not exe.exists()
            p.unlink()
        if op!="disable":
            if (root/"fail").exists():
                (root/"fail").unlink()
                sys.exit(1)
            child=subprocess.Popen([root/".local/bin/ade-server","serve","--remote"],cwd=root,start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            p.write_text(str(child.pid))
"""
