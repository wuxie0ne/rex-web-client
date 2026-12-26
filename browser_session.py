"""Browser login leases shared by API handlers and long-lived streams."""

import asyncio
import secrets
import time
from urllib.parse import urlsplit

from aiohttp import web

AUTHORIZED = web.RequestKey("authorized")
STREAM = web.RequestKey("stream", web.WebSocketResponse)


def require_authorized(request):
    """Recheck the original login after waiting, before committing new work."""
    if not request[AUTHORIZED]():
        raise web.HTTPUnauthorized()


def login_cookie(browser_origin):
    # Browsers share cookies across ports. Use the public port, which can
    # differ from the loopback listener behind an HTTPS reverse proxy.
    site = urlsplit(browser_origin)
    secure = site.scheme == "https"
    name = "__Host-rwp" if secure else "rwp"
    if site.port is not None:
        name += f"-{site.port}"
    return secure, name


class IdleLock:
    """Only explicit browser activity can postpone the idle deadline."""

    def __init__(self, logins, key, minutes, host):
        self.logins = logins
        self.key = key
        self.host = host
        # A public generation marker keeps delayed updates from a previous
        # login from changing a new login that shares the browser cookie.
        self.tag = secrets.token_hex(12)
        self.last = time.monotonic()
        self.timer = None
        self.update(minutes, 0)

    def update(self, minutes, age):
        if self.timer:
            self.timer.cancel()
        self.minutes = minutes
        self.last = max(self.last, time.monotonic() - age)
        deadline = self.logins.sessions[self.key]
        if minutes:
            deadline = min(deadline, self.last + minutes * 60)
        self.timer = asyncio.get_running_loop().call_at(
            deadline, self.logins.revoke, self.key
        )

    def headers(self):
        return {
            "X-Rex-Login": self.tag,
            "X-Rex-Idle-Ms": str(int((time.monotonic() - self.last) * 1000)),
            "X-Rex-Lock-Minutes": str(self.minutes),
        }


class BrowserSessions:
    """A gateway instance owns every code, deadline and cancellable stream."""

    def __init__(self, origin):
        self.origin = origin
        self.sessions = {}
        self.idle_locks = {}
        self.streams = {}
        self.codes = {}

    @property
    def cookie(self):
        return login_cookie(self.origin)[1]

    def authorized(self, key):
        idle = self.idle_locks.get(key)
        now = time.monotonic()
        return self.sessions.get(key, 0) > now and (not idle or idle.timer.when() > now)

    def consume_code(self, value):
        return self.codes.pop(value.strip(), 0) > time.monotonic()

    def revoke(self, key):
        self.sessions.pop(key, None)
        if idle := self.idle_locks.pop(key, None):
            idle.timer.cancel()
        for task in tuple(self.streams.get(key, ())):
            task.cancel()

    def issue(self, key, minutes, host):
        for old, expiry in list(self.sessions.items()):
            if expiry <= time.monotonic():
                self.revoke(old)
        self.sessions[key] = time.monotonic() + 8 * 3600
        idle = self.idle_locks[key] = IdleLock(self, key, minutes, host)
        return idle

    def shutdown(self):
        for key in set(self.sessions) | set(self.idle_locks) | set(self.streams):
            self.revoke(key)
        self.codes.clear()


LOGINS = web.AppKey("logins", BrowserSessions)
