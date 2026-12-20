"""Single-user Web password. Only the salt and a versioned verifier go to disk."""

import asyncio
import hashlib
import json
import os
import secrets
import tempfile
import time
from collections import deque

from aiohttp import web


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=256 << 20, dklen=32
    )


def valid(password):
    return (
        isinstance(password, str)
        and 15 <= len(password) <= 128
        and bool(password.strip())
        and password.isprintable()
    )


class Password:
    def __init__(self, path):
        self.path = path
        self.lock = asyncio.Lock()
        self.failures = deque()

    def configured(self):
        try:
            self.path.stat()
        except FileNotFoundError:
            return False
        return True

    def read(self):
        with self.path.open("rb") as f:
            data = json.loads(f.read(1024))
        if data["version"] != 1:
            raise ValueError
        salt = bytes.fromhex(data["salt"])
        digest = bytes.fromhex(data["scrypt"])
        if len(salt) != 16 or len(digest) != 32:
            raise ValueError
        return salt, digest

    def save(self, salt, digest):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=self.path.parent, delete_on_close=False, mode="w"
        ) as f:
            json.dump({"version": 1, "salt": salt.hex(), "scrypt": digest.hex()}, f)
            f.close()
            os.replace(f.name, self.path)

    def acquire(self):
        # Bound memory use and avoid a backlog of queued password guesses.
        if self.lock.locked():
            raise web.HTTPTooManyRequests(headers={"Retry-After": "1"})
        return self.lock

    async def verify(self, password):
        now = time.monotonic()
        while self.failures and self.failures[0] <= now - 60:
            self.failures.popleft()
        if len(self.failures) >= 5:
            raise web.HTTPTooManyRequests(
                headers={"Retry-After": str(int(61 - (now - self.failures[0])))}
            )
        try:
            salt, expected = self.read()
        except FileNotFoundError:
            raise web.HTTPForbidden()
        except (OSError, ValueError, KeyError, TypeError):
            raise web.HTTPServiceUnavailable() from None
        if valid(password):
            actual = await asyncio.to_thread(derive, password, salt)
            if secrets.compare_digest(actual, expected):
                self.failures.clear()
                return
        self.failures.append(time.monotonic())
        raise web.HTTPForbidden()


PASSWORD = web.AppKey("password", Password)
