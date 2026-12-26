"""Fixed and paired ADE hosts for the independent Web gateway."""

import asyncio
import json
import re
import secrets
import time

from aiohttp import ClientError, web

from ade import link, pairing
from ade.endpoint import CredentialsRejected, Endpoint, IncompatibleHost
from ade.settings import default_dir
from browser_session import AUTHORIZED, require_authorized
from https_endpoint import HttpsEndpoint
from state_file import write_json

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
        raise web.HTTPBadRequest(text="portico.invalid_appearance")
    return {"color": color, "icon": icon}


HOST_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")


class HttpsTargets:
    """Only the operator defines patterns. Always dial a validated concrete origin."""

    def __init__(self, rules):
        if not isinstance(rules, list) or not all(isinstance(r, str) for r in rules):
            raise ValueError("ade_pair_targets must be an array of HTTPS origins")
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
        raise web.HTTPBadRequest(text="portico.invalid_host_name")
    return value.strip()


class Machines:
    @classmethod
    def gateway(cls, config):
        settings = dict(config)
        if not settings.get("ade_hosts"):
            settings["ade_hosts"] = {
                "studio": {
                    "label": "Studio",
                    "socket": str(default_dir() / "host.sock"),
                }
            }
        return cls(settings, allow_pairing=True)

    def __init__(self, config, state=None, *, allow_pairing=False):
        self.allow_pairing = allow_pairing
        self.pair_targets = (
            HttpsTargets(config["ade_pair_targets"])
            if allow_pairing and "ade_pair_targets" in config
            else None
        )
        self.state = state or default_dir().parent / "standalone" / "machines.json"
        saved = json.loads(self.state.read_text()) if self.state.exists() else {}
        self.rows = {}
        self.ade = {}
        self.inactive = {}
        for h, settings in config.get("ade_hosts", {}).items():
            if not HOST_ID.fullmatch(h) or {"url", "address"}.intersection(
                saved.get(h, {})
            ):
                raise ValueError("invalid or conflicting ADE host id")
            self.ade[h] = Endpoint.from_config(settings).bind(self.identity_path(h))
            self.rows[h] = {
                "label": label(saved.get(h, {}).get("label", settings.get("label", h))),
                "enabled": True,
                "runtime": "ade",
            }
        for h, row in saved.items():
            if h in self.ade:
                continue
            if self.allow_pairing and row.get("runtime") == "ade" and "address" in row:
                if not HOST_ID.fullmatch(h):
                    raise ValueError("Invalid paired ADE host id")
                self.rows[h] = {
                    "runtime": "ade",
                    "address": pairing.origin(row["address"]),
                    "label": label(row["label"]),
                    "enabled": row["enabled"] is True,
                }
                if "key_id" in row:
                    if not re.fullmatch("[a-f0-9]{24}", row["key_id"]):
                        raise ValueError("invalid pairing key reference")
                    self.rows[h]["key_id"] = row["key_id"]
                if self.rows[h]["enabled"]:
                    self.ade[h] = self.paired_endpoint(h, self.rows[h]["address"])
                continue
            self.inactive[h] = row
        # Reserve explicit colors before assigning defaults to older records.
        for h, row in self.rows.items():
            style = saved.get(h, {})
            if style.get("color") in COLORS:
                row["color"] = style["color"]
            row["icon"] = style.get("icon") if style.get("icon") in ICONS else "remote"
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
            self.ade[h] = endpoint.pooled()

    def identity_path(self, h):
        return self.state.parent / "identities" / (h + ".id")

    def paired_endpoint(self, h, url, key_id=None):
        key = key_id or self.rows.get(h, {}).get("key_id", h)
        return Endpoint(
            url, None, str(self.state.parent / "paired" / (key + ".key"))
        ).bind(self.identity_path(h))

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
            raise web.HTTPForbidden(text="portico.pairing_disabled")
        if data.keys() - {"action", "revision", "url", "code", "label", "id"}:
            raise web.HTTPBadRequest()
        if data.get("revision") != self.revision:
            raise web.HTTPConflict(text="portico.config_changed")
        try:
            url = await link.resolve(data.get("url"), self.pair_targets)
            code = pairing.normalize_code(data.get("code"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text="portico.invalid_pair_request") from None
        name = label(data.get("label"))
        replace = data.get("id")
        old = None
        generation = None
        if replace is not None:
            if not isinstance(replace, str) or not self.rows.get(replace, {}).get(
                "address"
            ):
                raise web.HTTPNotFound()
            if not self.identity_path(replace).is_file():
                raise web.HTTPConflict(text="portico.verify_host_first")
            old = self.paired_endpoint(replace, self.rows[replace]["address"])
            generation = secrets.token_hex(12)
        if not replace and len(self.rows) >= 17:
            raise web.HTTPBadRequest(text="portico.host_limit")
        if self.registered_origin(url) and (not old or url != old.origin):
            raise web.HTTPConflict(text="portico.target_exists")
        if any(
            r["label"].casefold() == name.casefold()
            for k, r in self.rows.items()
            if k != replace
        ):
            raise web.HTTPConflict(text="portico.host_name_taken")
        if self.checks.locked():
            raise web.HTTPTooManyRequests(text="portico.probe_busy")
        h = replace or "A" + secrets.token_hex(6)
        endpoint = self.paired_endpoint(h, url, generation)
        async with self.checks:
            await link.check_target(url, self.pair_targets)
            async with link.connect(endpoint, code, authorized), self.lock:
                if not authorized():
                    raise web.HTTPUnauthorized()
                if data["revision"] != self.revision:
                    raise web.HTTPConflict(text="portico.pair_config_changed")
                row = {
                    "address": url,
                    "runtime": "ade",
                    "label": name,
                    "enabled": True,
                    "icon": "remote",
                    "color": next_color(self.rows),
                }
                if old:
                    row.update(
                        enabled=self.rows[h]["enabled"],
                        icon=self.rows[h]["icon"],
                        color=self.rows[h]["color"],
                        key_id=generation,
                    )
                elif any(
                    self.identity_path(key).is_file()
                    and self.identity_path(key).read_text().strip()
                    == endpoint.identity.host_id
                    for key in self.rows
                ):
                    raise web.HTTPConflict(text="portico.target_exists")
                self.save({**self.rows, h: row})
                previous = self.ade.pop(h, None)
                if row["enabled"]:
                    self.ade[h] = endpoint.pooled() if self.serving else endpoint
        if old:
            await self.disconnect(h, previous)
            try:
                # The previous address might now belong to another machine.
                revoked = await link.revoke(
                    Endpoint(url, None, old.token_file, identity=endpoint.identity)
                )
            finally:
                link.forget(old)
            return {**self.view(), "revoked": revoked}
        return self.view()

    def available(self, h):
        return h in self.ade

    def view(self):
        return {
            "revision": self.revision,
            "adePairing": self.allow_pairing
            and (self.pair_targets is None or bool(self.pair_targets.rules)),
            "nextColor": next_color(self.rows),
            "hosts": [
                dict(
                    id=h,
                    **{k: v for k, v in row.items() if k != "key_id"},
                    fixed="address" not in row,
                    available=self.available(h),
                    files=True,
                    transport="ade",
                )
                for h, row in self.rows.items()
            ],
        }

    def save(self, rows):
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(self.state, {**self.inactive, **rows})
        self.rows = rows
        self.revision = secrets.token_hex(8)

    async def disconnect(self, h, endpoint=None):
        # Detach the old generation before yielding. New listeners may arrive
        # while the previous transport drains after credential rotation.
        sockets = self.clients.pop(h, set())
        if endpoint is not None:
            await endpoint.close()
        await asyncio.gather(
            *(ws.close(code=4004) for ws in sockets), return_exceptions=True
        )

    async def cleanup(self, app):
        self.serving = False
        await asyncio.gather(*(self.disconnect(h) for h in list(self.clients)))
        await asyncio.gather(*(ep.close() for ep in self.ade.values()))

    async def update(self, data, authorized):
        forget = None
        async with self.lock:
            if not authorized():
                raise web.HTTPUnauthorized()
            if data.get("revision") != self.revision:
                raise web.HTTPConflict(text="portico.config_changed")
            rows = self.rows.copy()
            h = data.get("id")
            op = data.get("action")
            if not isinstance(h, str) or h not in rows:
                raise web.HTTPNotFound()
            elif op == "rename":
                rows[h] = dict(rows[h], label=label(data.get("label")))
            elif op == "appearance":
                rows[h] = dict(
                    rows[h], **appearance(data, rows[h]["color"], rows[h]["icon"])
                )
            elif "address" not in rows[h]:
                raise web.HTTPForbidden(text="portico.local_host_unsupported")
            elif op == "remove":
                if "address" in rows[h]:
                    forget = self.paired_endpoint(h, rows[h]["address"])
                del rows[h]
            elif op in ("enable", "disable"):
                rows[h] = dict(rows[h], enabled=op == "enable")
            else:
                raise web.HTTPBadRequest()
            if len({r["label"].casefold() for r in rows.values()}) != len(rows):
                raise web.HTTPConflict(text="portico.host_name_taken")
            self.save(rows)
            if op in ("remove", "disable"):
                endpoint = self.ade.pop(h, None)
                await self.disconnect(h, endpoint)
            elif op == "enable" and "address" in rows[h] and h not in self.ade:
                endpoint = self.paired_endpoint(h, rows[h]["address"])
                self.ade[h] = endpoint.pooled() if self.serving else endpoint
        if forget:
            try:
                revoked = await link.revoke(forget)
            finally:
                link.forget(forget)
                self.identity_path(h).unlink(missing_ok=True)
            return {**self.view(), "revoked": revoked}
        return self.view()

    async def check(self, data):
        if self.checks.locked():
            raise web.HTTPTooManyRequests(text="portico.probe_busy")
        h = data.get("id")
        if isinstance(h, str) and h in self.ade:
            async with self.checks:
                start = time.monotonic()
                try:
                    endpoint = self.ade[h]
                    async with endpoint.connection(refresh=True):
                        info = endpoint.identity.info
                    snapshot = await endpoint.request("terminals")
                    elapsed = round((time.monotonic() - start) * 1000)
                    metrics = (
                        await endpoint.request("diagnostics")
                        if "diagnostics" in info["capabilities"]
                        else None
                    )
                    if self.ade.get(h) is not endpoint:
                        raise web.HTTPGone()
                    return {
                        "metrics": metrics,
                        "version": snapshot["version"],
                        "revision": info["protocol_version"],
                        "server_version": info["server_version"],
                        "arch": info["arch"],
                        "count": len(snapshot["terminals"]),
                        "rpcMs": elapsed,
                    }
                except IncompatibleHost:
                    raise web.HTTPBadGateway(text="portico.host_incompatible")
                except CredentialsRejected:
                    raise web.HTTPBadGateway(
                        text="portico.host_credentials",
                        headers={"X-ADE-Error": "credentials"},
                    )
                except (OSError, RuntimeError, KeyError, ValueError, ClientError):
                    raise web.HTTPBadGateway(text="portico.host_unreachable")
        raise web.HTTPNotFound()

    async def api(self, request):
        if request.method == "GET":
            return web.json_response(self.view())
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        require_authorized(request)
        if data.get("action") == "check":
            result = await self.check(data)
            require_authorized(request)
            return web.json_response(result)
        try:
            if data.get("action") == "pair":
                return web.json_response(await self.pair(data, request[AUTHORIZED]))
            return web.json_response(await self.update(data, request[AUTHORIZED]))
        except OSError:
            raise web.HTTPInternalServerError(text="portico.config_save_failed")


REGISTRY = web.AppKey("machines", Machines)
