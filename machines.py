"""Server-owned SSH and HTTPS destinations and per-host Rex transports."""

import asyncio
import json
import os
import re
import secrets
import socket
import tempfile
import time
from pathlib import Path

from aiohttp import ClientError, web

from rexapi import HttpsEndpoint, RevisionError, Rex

# Stable identifiers shared with the appearance picker. Never accept CSS or SVG.
COLORS = (
    "slate",
    "violet",
    "teal",
    "blue",
    "orange",
    "rose",
    "green",
    "cyan",
    "pink",
    "indigo",
    "amber",
    "emerald",
    "red",
    "sky",
    "purple",
    "olive",
    "brown",
    "graphite",
)
ICONS = ("host", "remote", "terminal", "cloud", "cube", "code", "bolt", "chip")


def next_color(rows):
    used = [row.get("color") for row in rows.values()]
    return min(COLORS, key=used.count)


def appearance(data, default_color, default_icon):
    color = data.get("color", default_color)
    icon = data.get("icon", default_icon)
    if color not in COLORS or icon not in ICONS:
        raise web.HTTPBadRequest(text="请选择有效的机器颜色和图标")
    return {"color": color, "icon": icon}


ALIAS = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}")
HOST_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")
SSH = (
    "ssh",
    "-S",
    "none",
    "-oBatchMode=yes",
    "-oStrictHostKeyChecking=yes",
    "-oPermitLocalCommand=no",
    "-oConnectTimeout=6",
    "-oConnectionAttempts=1",
    "-oForwardAgent=no",
    "-oForwardX11=no",
    "-oProxyCommand=none",
    "-oServerAliveInterval=10",
    "-oServerAliveCountMax=3",
)


class HttpsTargets:
    """Only the operator defines patterns. Always dial a validated concrete origin."""

    def __init__(self, rules):
        if not isinstance(rules, list) or not all(isinstance(r, str) for r in rules):
            raise ValueError("https_targets must be an array of HTTPS origins")
        # A bare wildcard is shorthand for HTTPS only. Keep literal origins explicit.
        self.rules = list(
            dict.fromkeys(
                "https://" + rule if rule.startswith("*.") else rule for rule in rules
            )
        )
        self.exact = {}
        self.patterns = []
        for rule in self.rules:
            if "*" not in rule:
                self.exact[rule] = HttpsEndpoint(rule)
                continue
            # A nonempty wildcard at the end of the first label only.
            prefix, _, suffix = rule.partition("*")
            if (
                not re.fullmatch(r"https://[a-z0-9-]*", prefix)
                or not suffix.startswith(".")
                or suffix.count(".") < 2
            ):
                raise ValueError("expected https://[prefix]*.domain.example[:port]")
            HttpsEndpoint(prefix + "x" + suffix)
            self.patterns.append((prefix, suffix))

    def __contains__(self, origin):
        if not isinstance(origin, str):
            return False
        if origin in self.exact:
            return True
        for prefix, suffix in self.patterns:
            if not origin.startswith(prefix) or not origin.endswith(suffix):
                continue
            variable = origin[len(prefix) : -len(suffix)]
            if variable and "." not in variable:
                try:
                    HttpsEndpoint(origin)
                except ValueError:
                    return False
                return True
        return False

    def __getitem__(self, origin):
        if origin not in self:
            raise KeyError(origin)
        return self.exact.get(origin) or HttpsEndpoint(origin)


def candidates(config):
    if "ssh_targets" in config:
        names = config["ssh_targets"]
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ValueError("ssh_targets must be an array of SSH aliases")
    else:
        names = []
        try:
            lines = (Path.home() / ".ssh/config").read_text().splitlines()
        except OSError:
            lines = []
        for line in lines:
            tokens = line.split("#", 1)[0].split()
            if tokens and tokens[0].lower() == "host":
                names.extend(tokens[1:])
    return sorted({n for n in names if ALIAS.fullmatch(n)})


async def stop(proc):
    if proc and proc.returncode is None:
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 2)
        except TimeoutError:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass


class Forward:
    def __init__(self, alias, *, require_python=False):
        self.require_python = require_python
        self.alias = alias
        self.lock = asyncio.Lock()
        self.proc = self.directory = None
        self.retired = False

    async def cleanup(self):
        await stop(self.proc)
        self.proc = None
        if self.directory:
            self.directory.cleanup()
            self.directory = None

    async def close(self):
        self.retired = True
        async with self.lock:
            await self.cleanup()

    async def path(self):
        async with self.lock:
            if self.retired:
                raise web.HTTPGone()
            if self.proc and self.proc.returncode is None and self.socket.is_socket():
                return str(self.socket)
            await self.cleanup()
            try:
                async with asyncio.timeout(12):
                    return await self.start()
            except BaseException:
                await self.cleanup()
                raise

    async def start(self):
        opts = {
            "stdin": asyncio.subprocess.DEVNULL,
            "stderr": asyncio.subprocess.DEVNULL,
        }
        self.proc = await asyncio.create_subprocess_exec(
            *SSH,
            "-T",
            "-oClearAllForwardings=yes",
            self.alias,
            "test -x /usr/bin/python3 && id -u" if self.require_python else "id -u",
            stdout=asyncio.subprocess.PIPE,
            **opts,
        )
        uid = await self.proc.stdout.readline()
        if not re.fullmatch(rb"[0-9]{1,10}\n", uid) or await self.proc.wait():
            raise OSError("uid")
        self.directory = tempfile.TemporaryDirectory(
            prefix="rw-", dir=f"/run/user/{os.getuid()}"
        )
        self.socket = Path(self.directory.name) / "rex"
        remote = f"/run/user/{int(uid)}/rex/server.sock"
        self.proc = await asyncio.create_subprocess_exec(
            *SSH,
            "-NT",
            "-oExitOnForwardFailure=yes",
            "-L",
            f"{self.socket}:{remote}",
            self.alias,
            stdout=asyncio.subprocess.DEVNULL,
            **opts,
        )
        while not self.socket.is_socket():
            if self.proc.returncode is not None:
                raise OSError("forward")
            await asyncio.sleep(0.04)
        return str(self.socket)


def label(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 40
    ):
        raise web.HTTPBadRequest(text="名称应为 1–40 个可见字符")
    return value.strip()


class Machines:
    def __init__(self, config, state=None):
        self.config = config
        self.allowed = candidates(config)
        self.https = HttpsTargets(config.get("https_targets", []))
        self.state = (
            state
            or Path(
                os.environ.get(
                    "REX_WEB_STATE_DIR", Path.home() / ".local/state/rex-web"
                )
            )
            / "machines.json"
        )
        self.local = config.get("local_id", "local")
        if not HOST_ID.fullmatch(self.local):
            raise ValueError("invalid local id")
        self.socket = config.get(
            "local_socket", f"/run/user/{os.getuid()}/rex/server.sock"
        )
        labels = config.get("labels", {})
        self.rows = {
            self.local: {
                "label": labels.get(self.local, socket.gethostname()),
                "enabled": True,
            }
        }
        seeds = config.get("initial_ssh", {})
        saved = (
            json.loads(self.state.read_text())
            if self.state.exists()
            else {
                h: {"label": labels.get(h, alias), "alias": alias, "enabled": True}
                for h, alias in seeds.items()
            }
        )
        for h, row in saved.items():
            if h == self.local:
                self.rows[h]["label"] = label(row["label"])
                continue
            if "url" in row:
                if HOST_ID.fullmatch(h):
                    self.rows[h] = {
                        "url": HttpsEndpoint(row["url"]).origin,
                        **(
                            {"fileSSH": row["fileSSH"]}
                            if row.get("fileSSH") in self.allowed
                            else {}
                        ),
                        "label": label(row["label"]),
                        "enabled": row["enabled"] is True,
                    }
                continue
            alias = row.get("alias", seeds.get(h, ""))
            if HOST_ID.fullmatch(h) and ALIAS.fullmatch(alias):
                self.rows[h] = {
                    "alias": alias,
                    "label": label(row["label"]),
                    "enabled": row["enabled"] is True,
                }
        # Reserve explicit colors before assigning defaults to older records.
        for h, row in self.rows.items():
            style = saved.get(h, {})
            if style.get("color") in COLORS:
                row["color"] = style["color"]
            row["icon"] = (
                style.get("icon")
                if style.get("icon") in ICONS
                else ("host" if h == self.local else "remote")
            )
        for row in self.rows.values():
            if "color" not in row:
                row["color"] = next_color(self.rows)
        self.revision = secrets.token_hex(8)
        self.forwards = {}
        self.clients = {}
        self.file_versions = {}
        self.checks = asyncio.Semaphore(3)
        self.lock = asyncio.Lock()

    def permitted(self, row):
        if "url" in row:
            return row["url"] in self.https
        return row.get("alias") in self.allowed

    def has_files(self, h):
        return self.available(h) and (
            "url" not in self.rows[h] or self.rows[h].get("fileSSH") in self.allowed
        )

    def available(self, h):
        return h == self.local or (
            h in self.rows and self.rows[h]["enabled"] and self.permitted(self.rows[h])
        )

    def alias(self, h):
        if not self.available(h):
            raise web.HTTPNotFound()
        if not self.has_files(h):
            raise web.HTTPForbidden(text="未启用 SSH 文件访问")
        row = self.rows[h]
        return row["fileSSH"] if "url" in row else row.get("alias")

    def forward(self, h):
        if h not in self.forwards:
            self.forwards[h] = Forward(self.rows[h]["alias"])
        return self.forwards[h]

    async def path(self, h):
        if not self.available(h):
            raise web.HTTPGone()
        if h == self.local:
            return self.socket
        if "url" in self.rows[h]:
            return self.https[self.rows[h]["url"]]
        forward = self.forward(h)
        path = await forward.path()
        if self.forwards.get(h) is not forward:
            raise web.HTTPGone()
        return path

    def view(self):
        return {
            "revision": self.revision,
            "targets": self.allowed,
            "httpsTargets": self.https.rules,
            "nextColor": next_color(self.rows),
            "hosts": [
                dict(
                    id=h,
                    **row,
                    fixed=h == self.local,
                    available=self.available(h),
                    files=self.has_files(h),
                    transport="local"
                    if h == self.local
                    else "https"
                    if "url" in row
                    else "ssh",
                )
                for h, row in self.rows.items()
            ],
        }

    def save(self, rows):
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=self.state.parent, delete_on_close=False, mode="w"
        ) as f:
            json.dump(rows, f)
            f.close()
            os.replace(f.name, self.state)
        self.rows = rows
        self.revision = secrets.token_hex(8)

    async def disconnect(self, h):
        forward = self.forwards.pop(h, None)
        sockets = self.clients.pop(h, set())
        await asyncio.gather(
            *(ws.close(code=4004) for ws in sockets),
            *([forward.close()] if forward else []),
            return_exceptions=True,
        )

    async def cleanup(self, app):
        await asyncio.gather(
            *(self.disconnect(h) for h in self.forwards.keys() | self.clients.keys())
        )

    def destination(self, data):
        if "url" in data:
            origin = data["url"]
            if "alias" not in data and isinstance(origin, str) and origin in self.https:
                return {"url": origin}
        elif data.get("alias") in self.allowed:
            return {"alias": data["alias"]}
        return None

    async def check_file_ssh(self, data):
        h = data.get("id")
        url = (
            data.get("url")
            if h is None
            else self.rows.get(h, {}).get("url")
            if isinstance(h, str) and self.available(h)
            else None
        )
        alias = data.get("fileSSH")
        if (
            not isinstance(url, str)
            or url not in self.https
            or alias not in self.allowed
        ):
            raise web.HTTPForbidden(text="请选择已授权的目标")
        if self.checks.locked():
            raise web.HTTPTooManyRequests(text="检测繁忙，请稍后重试")
        async with self.checks:
            forward = Forward(alias, require_python=True)
            try:
                async with asyncio.timeout(20):
                    async with Rex(self.https[url]) as direct:
                        expected = (await direct.call("server.status")).get("host_id")
                    async with Rex(await forward.path()) as tunnel:
                        actual = (await tunnel.call("server.status")).get("host_id")
                    if not expected or actual != expected:
                        raise web.HTTPConflict(
                            text="SSH 与 HTTPS 的 Rex 主机或账号不匹配"
                        )
                    return {"verified": True}
            except (OSError, RuntimeError, ValueError, KeyError, ClientError):
                raise web.HTTPBadGateway(
                    text="请检查 HTTPS、SSH 别名、主机密钥和远端 Python"
                )
            finally:
                await forward.close()

    async def update(self, data):
        # Network validation must not hold the configuration lock.
        if data.get("action") == "add" and "url" in data:
            if not self.destination(data):
                raise web.HTTPBadRequest(text="请选择已授权的目标")
            await self.check({"url": data["url"]})
        if data.get("action") in ("add", "fileSSH") and data.get("fileSSH") is not None:
            if data["action"] == "add" and ("id" in data or "url" not in data):
                raise web.HTTPBadRequest()
            await self.check_file_ssh(data)
        async with self.lock:
            if data.get("revision") != self.revision:
                raise web.HTTPConflict(text="配置已更新，请刷新后重试")
            rows = self.rows.copy()
            h = data.get("id")
            op = data.get("action")
            if op == "add":
                dest = self.destination(data)
                if not dest or len(rows) >= 17:
                    raise web.HTTPBadRequest(
                        text="目标不在允许名单中或已达到 16 台上限"
                    )
                if any(dest.items() <= r.items() for r in rows.values()):
                    raise web.HTTPConflict(text="此目标已添加")
                h = "M" + secrets.token_hex(6)
                rows[h] = {
                    **dest,
                    **appearance(data, next_color(rows), "remote"),
                    **({"fileSSH": data["fileSSH"]} if data.get("fileSSH") else {}),
                    "label": label(data.get("label")),
                    "enabled": True,
                }
            elif not isinstance(h, str) or h not in rows:
                raise web.HTTPNotFound()
            elif op == "rename":
                rows[h] = dict(rows[h], label=label(data.get("label")))
            elif op == "appearance":
                rows[h] = dict(
                    rows[h], **appearance(data, rows[h]["color"], rows[h]["icon"])
                )
            elif h == self.local:
                raise web.HTTPForbidden(text="本机不支持此操作")
            elif op == "fileSSH":
                if "url" not in rows[h] or "fileSSH" not in data:
                    raise web.HTTPBadRequest()
                rows[h] = rows[h].copy()
                if data["fileSSH"] is None:
                    rows[h].pop("fileSSH", None)
                else:
                    rows[h]["fileSSH"] = data["fileSSH"]
            elif op == "remove":
                del rows[h]
            elif op in ("enable", "disable"):
                if op == "enable" and not self.permitted(rows[h]):
                    raise web.HTTPForbidden(text="请选择已授权的目标")
                rows[h] = dict(rows[h], enabled=op == "enable")
            else:
                raise web.HTTPBadRequest()
            if len({r["label"].casefold() for r in rows.values()}) != len(rows):
                raise web.HTTPConflict(text="请使用不同的机器名称")
            rebound = op == "fileSSH" and self.rows[h].get("fileSSH") != rows[h].get(
                "fileSSH"
            )
            self.save(rows)
            # Disabling/removing disconnects all clients. Rebinding only revokes
            # file writes, even if the previous alias is restored before commit.
            if rebound:
                self.file_versions[h] = self.file_versions.get(h, 0) + 1
            if op == "remove":
                self.file_versions.pop(h, None)
            if op in ("remove", "disable"):
                await self.disconnect(h)
            return self.view()

    async def check(self, data):
        if self.checks.locked():
            raise web.HTTPTooManyRequests(text="检测繁忙，请稍后重试")
        h = data.get("id")
        temporary = None
        endpoint = None
        if isinstance(h, str) and self.available(h):
            if "url" in self.rows[h]:
                endpoint = self.https[self.rows[h]["url"]]
        elif h is None and self.destination(data):
            if "url" in data:
                endpoint = self.https[data["url"]]
            else:
                temporary = Forward(data["alias"])
        else:
            raise web.HTTPForbidden(text="请选择已授权的目标")
        async with self.checks:
            try:
                async with asyncio.timeout(20):
                    path = endpoint or await (
                        temporary.path() if temporary else self.path(h)
                    )
                    async with Rex(path) as rex:
                        start = time.monotonic()
                        version = await rex.call("server.version")
                        elapsed = round((time.monotonic() - start) * 1000)
                        sessions = await rex.call("session.list")
                        return {
                            "version": version["rex_version"],
                            "rpcMs": elapsed,
                            "revision": version["api_revision"],
                            "count": len(sessions.get("sessions", [])),
                        }
            except RevisionError:
                raise web.HTTPBadGateway(text="Rex API 不兼容，需要 rev 31")
            except (OSError, EOFError, RuntimeError, KeyError, ValueError, ClientError):
                raise web.HTTPBadGateway(
                    text="连接失败，请检查 HTTPS 地址、证书和远端 Rex 权限"
                    if endpoint
                    else "连接失败，请在服务端检查 SSH、主机密钥和远端 Rex"
                )
            finally:
                if temporary:
                    await temporary.close()

    async def api(self, request):
        if request.method == "GET":
            return web.json_response(self.view())
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        if data.get("action") == "checkFileSSH":
            return web.json_response(await self.check_file_ssh(data))
        if data.get("action") == "check":
            return web.json_response(await self.check(data))
        try:
            return web.json_response(await self.update(data))
        except OSError:
            raise web.HTTPInternalServerError(text="配置保存失败，原配置未更改")


REGISTRY = web.AppKey("machines", Machines)
