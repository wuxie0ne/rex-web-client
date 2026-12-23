"""Explicit ACP v1 history discovery. Only short-lived handles leave the host."""

import asyncio
import secrets
from datetime import datetime

from .acp import Connection, ProtocolError, WorkingDirectory
from .acp_history import child_session

DISCOVERY_TIMEOUT = 15
SELECTION_TTL = 300


def timestamp(value):
    if isinstance(value, str) and len(value) <= 40:
        try:
            return datetime.fromisoformat(value).isoformat()
        except ValueError:
            pass
    return ""


class Page:
    """A single bounded session/list response, independent of live conversations."""

    def __init__(self, scope, argv, cursor, clients):
        self.scope, self.argv = scope, argv
        self.cursor = self.next_cursor = None
        self.tokens = {}
        self.waiters = 0
        self.closing = False
        self.clients = clients
        # Tokens outlive the list process. Retain the directory alone.
        self.directory = WorkingDirectory(scope[1])
        self.task = asyncio.create_task(self.discover(cursor))

    def active(self, session):
        # Catch aliases for the same command as well as simultaneous loads.
        # ACP v1 has no way to check whether another application owns it.
        return any(
            client.argv == self.argv and client.session == session
            for client in self.clients.values()
        )

    async def discover(self, cursor):
        _, cwd = self.scope
        probe = Connection(self.argv, self.directory)
        try:
            async with asyncio.timeout(DISCOVERY_TIMEOUT):
                await probe.start()
                await probe.initialize(recovery=True)
                self.directory.check()
                params = {"cursor": cursor} if cursor else {}
                probe.request("session/list", cwd=cwd, **params)
                data = await probe.response()
                self.directory.check()
                if not data or not isinstance(data.get("sessions"), list):
                    raise ProtocolError("history_unavailable")
                return self.results(data)
        # Cache only a public error code, not the exception with its frames
        # and the unfiltered response from the adapter.
        except ProtocolError as exc:
            return str(exc)
        except TimeoutError:
            return "startup_timeout"
        except OSError:
            return "history_unavailable" if probe.process else "launch_failed"
        except (ValueError, RecursionError, AttributeError, KeyError, TypeError):
            return "protocol_error"
        finally:
            self.closing = True
            if probe.process:
                await probe.cleanup()

    def results(self, data):
        _, cwd = self.scope
        rows, seen = [], set()
        for item in data["sessions"]:
            # Filter again even when the provider claims to honour cwd. Never
            # resolve paths supplied by the provider or pass metadata through.
            if (
                not isinstance(item, dict)
                or item.get("cwd") != cwd
                or child_session(item)
            ):
                continue
            session = item.get("sessionId")
            if (
                not isinstance(session, str)
                or not 0 < len(session) <= 4096
                or session in seen
            ):
                continue
            seen.add(session)
            if len(seen) > 512:
                raise ProtocolError("history_unavailable")
            active = self.active(session)
            token = None
            if not active:
                token = secrets.token_urlsafe(24)
                self.tokens[token] = session
            title = item.get("title")
            if not isinstance(title, str) or title == session:
                title = ""
            rows.append(
                {
                    "token": token,
                    "title": "".join(c for c in title[:256] if c.isprintable()).strip(),
                    "updated_at": timestamp(item.get("updatedAt")),
                    "active": active,
                }
            )
        cursor = data.get("nextCursor")
        if cursor is not None:
            if not isinstance(cursor, str) or not 0 < len(cursor) <= 4096:
                raise ProtocolError("protocol_error")
            self.cursor, self.next_cursor = secrets.token_urlsafe(24), cursor
        return {"cwd": cwd, "sessions": rows, "cursor": self.cursor}

    async def read(self, request):
        self.waiters += 1
        try:
            # Requests with the same key share a single probe. A lost
            # connection should not strand a slow adapter until its timeout.
            while not self.task.done():
                await asyncio.wait([self.task], timeout=0.25)
                if not request.transport or request.transport.is_closing():
                    raise ProtocolError("unavailable")
            if self.task.cancelled():
                raise ProtocolError("unavailable")
            result = self.task.result()
            if isinstance(result, str):
                raise ProtocolError(result)
            return result
        finally:
            self.waiters -= 1
            if not self.waiters:
                self.stop()

    def stop(self):
        # A second cancellation during shutdown must not interrupt cleanup.
        if not self.closing and not self.task.cancelling():
            self.task.cancel()


class Recovery:
    def __init__(self, clients):
        self.clients = clients
        self.pages = {}

    def drop(self, key):
        page = self.pages.pop(key)
        page.timer.cancel()
        page.directory.close()

    def begin(self, key, scope, argv, cursor):
        if cursor is not None:
            cursor = next(
                (
                    page.next_cursor
                    for page in self.pages.values()
                    if page.scope == scope
                    and page.cursor == cursor
                    and page.directory.current()
                ),
                None,
            )
            if cursor is None:
                raise ProtocolError("stale")
        if sum(not page.task.done() for page in self.pages.values()) >= 4:
            raise ProtocolError("busy")
        if key in self.pages:
            raise ProtocolError("stale")
        if len(self.pages) >= 16:
            oldest = next(k for k, page in self.pages.items() if page.task.done())
            self.drop(oldest)
        page = self.pages[key] = Page(scope, argv, cursor, self.clients)
        page.timer = asyncio.get_running_loop().call_later(
            SELECTION_TTL, self.drop, key
        )

    async def read(self, key, request):
        page = self.pages.get(key)
        if page is None:
            raise ProtocolError("stale")
        return await page.read(request)

    def select(self, scope, token):
        for page in self.pages.values():
            if scope != page.scope or token not in page.tokens:
                continue
            page.directory.check()
            session = page.tokens.pop(token)
            if page.active(session):
                raise ProtocolError("already_active")
            return session
        raise ProtocolError("stale")

    async def shutdown(self):
        tasks = []
        for page in self.pages.values():
            page.timer.cancel()
            page.stop()
            tasks.append(page.task)
        await asyncio.gather(*tasks, return_exceptions=True)
        for key in list(self.pages):
            self.drop(key)
