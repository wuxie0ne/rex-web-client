"""Fixed and paired ADE hosts, the local Rex socket and authorized Rex origins."""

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

import files
from ade import link, pairing
from ade.endpoint import CredentialsRejected, Endpoint
from ade.settings import default_dir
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


HOST_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")


def action_rules(rules):
    """Scope Lua names to the local socket or an exact configured Rex origin."""
    if not isinstance(rules, dict):
        raise TypeError("rex_actions must map local or an HTTPS origin to names")
    result = {}
    for scope, names in rules.items():
        if scope != "local":
            HttpsEndpoint(scope)
        if not isinstance(names, list) or any(
            not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_]+", name)
            for name in names
        ):
            raise ValueError("expected an array of Rex action names")
        result[scope] = tuple(dict.fromkeys(names))
    return result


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


def label(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 40
    ):
        raise web.HTTPBadRequest(text="名称应为 1–40 个可见字符")
    return value.strip()


class Machines:
    @classmethod
    def preview(cls, config, *, standalone):
        """Use the same discovery and state for the gateway and diagnostics."""
        settings = dict(config)
        root = default_dir().parent
        if standalone:
            settings.update(rex_local=False, https_targets=[])
            root /= "standalone"
        sock = default_dir() / "host.sock"
        if not settings.get("ade_hosts") and (standalone or sock.is_socket()):
            settings["ade_hosts"] = {"studio": {"label": "Studio", "socket": str(sock)}}
        return cls(settings, root / "machines.json", allow_pairing=True)

    def __init__(self, config, state=None, *, allow_pairing=False):
        self.https = HttpsTargets(config.get("https_targets", []))
        self.allow_pairing = allow_pairing
        self.pair_targets = (
            HttpsTargets(config["ade_pair_targets"])
            if allow_pairing and "ade_pair_targets" in config
            else None
        )
        self.state = (
            state
            or Path(
                os.environ.get(
                    "REX_WEB_STATE_DIR", Path.home() / ".local/state/rex-web"
                )
            )
            / "machines.json"
        )
        self.local = (
            config.get("local_id", "local") if config.get("rex_local", True) else None
        )
        if self.local is not None and not HOST_ID.fullmatch(self.local):
            raise ValueError("invalid local id")
        self.socket = config.get(
            "local_socket", f"/run/user/{os.getuid()}/rex/server.sock"
        )
        self.actions = action_rules(config.get("rex_actions", {})) if self.local else {}
        labels = config.get("labels", {})
        saved = json.loads(self.state.read_text()) if self.state.exists() else {}
        self.rows = {}
        self.ade = {}
        self.inactive = {}
        for h, settings in config.get("ade_hosts", {}).items():
            if (
                not HOST_ID.fullmatch(h)
                or h == self.local
                or {"url", "address"}.intersection(saved.get(h, {}))
            ):
                raise ValueError("invalid or conflicting ADE host id")
            self.ade[h] = Endpoint.from_config(settings)
            self.rows[h] = {
                "label": label(saved.get(h, {}).get("label", settings.get("label", h))),
                "enabled": True,
                "runtime": "ade",
            }
        if self.local:
            self.rows[self.local] = {
                "label": labels.get(self.local, socket.gethostname()),
                "enabled": True,
            }
        self.needs_backup = False
        for h, row in saved.items():
            if h in self.ade:
                continue
            if self.allow_pairing and row.get("runtime") == "ade" and "address" in row:
                if not HOST_ID.fullmatch(h) or h == self.local:
                    raise ValueError("Invalid paired ADE host id")
                self.rows[h] = {
                    "runtime": "ade",
                    "address": pairing.origin(row["address"]),
                    "label": label(row["label"]),
                    "enabled": row["enabled"] is True,
                }
                if self.rows[h]["enabled"]:
                    self.ade[h] = self.paired_endpoint(h, self.rows[h]["address"])
                continue
            if row.get("runtime") == "ade" or self.local is None:
                self.inactive[h] = row
                continue
            if h == self.local:
                self.rows[h]["label"] = label(row["label"])
                continue
            # An old alias has no verified HTTPS identity. Never guess a URL or
            # fall back to the local filesystem. Keep the original for recovery.
            if not HOST_ID.fullmatch(h) or "url" not in row:
                self.needs_backup = True
                continue
            if row.keys() - {"url", "label", "enabled", "color", "icon"}:
                self.needs_backup = True
            self.rows[h] = {
                "url": HttpsEndpoint(row["url"]).origin,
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
        self.clients = {}
        self.serving = False
        self.checks = asyncio.Semaphore(3)
        self.lock = asyncio.Lock()

    async def start(self, app):
        # Diagnostics and pairing probes have no gateway cleanup lifecycle.
        self.serving = True
        for h, endpoint in self.ade.items():
            if endpoint.socket is None:
                self.ade[h] = endpoint.pooled()

    def paired_endpoint(self, h, url):
        return Endpoint(url, None, str(self.state.parent / "paired" / (h + ".key")))

    def registered_origin(self, url):
        url = url.removesuffix(":443")
        return any(
            row.get("address") == url or row.get("url", "").removesuffix(":443") == url
            for row in self.rows.values()
        ) or any(ep.origin.removesuffix(":443") == url for ep in self.ade.values())

    async def pair(self, data, authorized):
        if (
            not self.allow_pairing
            or self.pair_targets is not None
            and not self.pair_targets.rules
        ):
            raise web.HTTPForbidden(text="此网关未开放 ADE 配对")
        if data.keys() - {"action", "revision", "url", "code", "label"}:
            raise web.HTTPBadRequest()
        if data.get("revision") != self.revision:
            raise web.HTTPConflict(text="配置已更新，请刷新后重试")
        try:
            url = pairing.origin(data.get("url"))
            code = pairing.normalize_code(data.get("code"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text="请输入 HTTPS 地址和完整的配对码") from None
        name = label(data.get("label"))
        if len(self.rows) >= 17:
            raise web.HTTPBadRequest(text="已达到 16 台远程主机上限")
        if self.registered_origin(url):
            raise web.HTTPConflict(text="此目标已添加")
        if any(r["label"].casefold() == name.casefold() for r in self.rows.values()):
            raise web.HTTPConflict(text="请使用不同的机器名称")
        if self.checks.locked():
            raise web.HTTPTooManyRequests(text="检测繁忙，请稍后重试")
        h = "A" + secrets.token_hex(6)
        endpoint = self.paired_endpoint(h, url)
        async with self.checks:
            await link.check_target(url, self.pair_targets)
            async with link.connect(endpoint, code, authorized), self.lock:
                if not authorized():
                    raise web.HTTPUnauthorized()
                if data["revision"] != self.revision:
                    raise web.HTTPConflict(text="配置已更新，请刷新并重新生成配对码")
                row = {
                    "address": url,
                    "runtime": "ade",
                    "label": name,
                    "enabled": True,
                    "icon": "remote",
                    "color": next_color(self.rows),
                }
                self.save({**self.rows, h: row})
                self.ade[h] = endpoint.pooled() if self.serving else endpoint
        return self.view()

    def available(self, h):
        return (
            h in self.ade
            or (self.local is not None and h == self.local)
            or (
                h in self.rows
                and self.rows[h]["enabled"]
                and "url" in self.rows[h]
                and self.rows[h]["url"] in self.https
            )
        )

    def allowed_actions(self, h):
        if not self.actions or not self.available(h) or h in self.ade:
            return ()
        # Host labels, aliases and the list of connectable machines can
        # change independently. Neither a label nor a wildcard grants Lua.
        scope = "local" if h == self.local else self.rows[h]["url"]
        return self.actions.get(scope, ())

    async def path(self, h):
        if not self.available(h) or h in self.ade:
            raise web.HTTPGone()
        if h == self.local:
            return self.socket
        return self.https[self.rows[h]["url"]]

    def view(self):
        return {
            "revision": self.revision,
            "httpsTargets": self.https.rules,
            "adePairing": self.allow_pairing
            and (self.pair_targets is None or bool(self.pair_targets.rules)),
            "nextColor": next_color(self.rows),
            "hosts": [
                dict(
                    id=h,
                    **row,
                    **({"rexActions": True} if self.allowed_actions(h) else {}),
                    fixed=h == self.local or (h in self.ade and "address" not in row),
                    available=self.available(h),
                    files=h == self.local or row.get("runtime") == "ade",
                    transport="ade"
                    if row.get("runtime") == "ade"
                    else ("local" if h == self.local else "https"),
                )
                for h, row in self.rows.items()
            ],
        }

    def save(self, rows):
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=self.state.parent, delete_on_close=False, mode="w"
        ) as f:
            json.dump({**self.inactive, **rows}, f)
            f.close()
            if self.needs_backup:
                try:
                    os.link(self.state, self.state.with_suffix(".json.before-https"))
                except FileExistsError:
                    pass
            os.replace(f.name, self.state)
            self.needs_backup = False
        self.rows = rows
        self.revision = secrets.token_hex(8)

    async def disconnect(self, h):
        sockets = self.clients.pop(h, set())
        await asyncio.gather(
            *(ws.close(code=4004) for ws in sockets), return_exceptions=True
        )

    async def cleanup(self, app):
        self.serving = False
        await asyncio.gather(*(self.disconnect(h) for h in list(self.clients)))
        await asyncio.gather(
            *(ep.close() for ep in self.ade.values() if ep.socket is None)
        )

    async def update(self, data):
        forget = None
        # Network validation must not hold the configuration lock.
        if data.get("action") == "add":
            url = data.get("url")
            if (
                data.keys() - {"action", "revision", "url", "label", "color", "icon"}
                or not isinstance(url, str)
                or url not in self.https
            ):
                raise web.HTTPBadRequest(text="请选择已授权的目标")
            await self.check({"url": url})
        async with self.lock:
            if data.get("revision") != self.revision:
                raise web.HTTPConflict(text="配置已更新，请刷新后重试")
            rows = self.rows.copy()
            h = data.get("id")
            op = data.get("action")
            if op == "add":
                if len(rows) >= 17:
                    raise web.HTTPBadRequest(
                        text="目标不在允许名单中或已达到 16 台上限"
                    )
                if self.registered_origin(url):
                    raise web.HTTPConflict(text="此目标已添加")
                h = "M" + secrets.token_hex(6)
                rows[h] = {
                    "url": url,
                    **appearance(data, next_color(rows), "remote"),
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
            elif h == self.local or (h in self.ade and "address" not in rows[h]):
                raise web.HTTPForbidden(text="本机不支持此操作")
            elif op == "remove":
                if "address" in rows[h]:
                    forget = self.paired_endpoint(h, rows[h]["address"])
                del rows[h]
            elif op in ("enable", "disable"):
                if (
                    op == "enable"
                    and "address" not in rows[h]
                    and rows[h]["url"] not in self.https
                ):
                    raise web.HTTPForbidden(text="请选择已授权的目标")
                rows[h] = dict(rows[h], enabled=op == "enable")
            else:
                raise web.HTTPBadRequest()
            if len({r["label"].casefold() for r in rows.values()}) != len(rows):
                raise web.HTTPConflict(text="请使用不同的机器名称")
            self.save(rows)
            if op in ("remove", "disable"):
                endpoint = self.ade.pop(h, None)
                if endpoint is not None:
                    await endpoint.close()
                await self.disconnect(h)
            elif op == "enable" and "address" in rows[h] and h not in self.ade:
                endpoint = self.paired_endpoint(h, rows[h]["address"])
                self.ade[h] = endpoint.pooled() if self.serving else endpoint
        if forget:
            try:
                revoked = await link.revoke(forget)
            finally:
                link.forget(forget)
            return {**self.view(), "revoked": revoked}
        return self.view()

    async def check(self, data):
        if self.checks.locked():
            raise web.HTTPTooManyRequests(text="检测繁忙，请稍后重试")
        h = data.get("id")
        url = data.get("url")
        if isinstance(h, str) and h in self.ade:
            async with self.checks:
                start = time.monotonic()
                try:
                    snapshot = await self.ade[h].request("terminals")
                    return {
                        "version": snapshot["version"],
                        "revision": 1,
                        "count": len(snapshot["terminals"]),
                        "rpcMs": round((time.monotonic() - start) * 1000),
                    }
                except CredentialsRejected:
                    raise web.HTTPBadGateway(
                        text="ADE 主机拒绝了连接凭证",
                        headers={"X-ADE-Error": "credentials"},
                    )
                except (OSError, RuntimeError, KeyError, ValueError, ClientError):
                    raise web.HTTPBadGateway(text="无法连接 ADE 主机")
        if isinstance(h, str) and self.available(h):
            path = await self.path(h)
        elif (
            h is None
            and isinstance(url, str)
            and url in self.https
            and not data.keys() - {"action", "url", "revision"}
        ):
            path = self.https[url]
        else:
            raise web.HTTPForbidden(text="请选择已授权的目标")
        async with self.checks:
            try:
                async with asyncio.timeout(20):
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
                    if isinstance(path, HttpsEndpoint)
                    else "连接失败，请检查本机 Rex 服务"
                )

    async def api(self, request):
        if request.method == "GET":
            return web.json_response(self.view())
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        if data.get("action") == "check":
            return web.json_response(await self.check(data))
        try:
            if data.get("action") == "pair":
                return web.json_response(
                    await self.pair(data, request[files.AUTHORIZED])
                )
            return web.json_response(await self.update(data))
        except OSError:
            raise web.HTTPInternalServerError(text="配置保存失败，原配置未更改")


REGISTRY = web.AppKey("machines", Machines)
