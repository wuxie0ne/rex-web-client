"""Rex input permission and size ownership for one browser connection."""

import asyncio

from rexapi import TERM


class PaneControl:
    def __init__(self, ws, rex, ref):
        self.ws, self.rex, self.ref = ws, rex, ref
        # Input is a grant from the browser. Ownership is a separate Rex
        # arbitration for size and theme, never a lock on other clients' input.
        self.ready = self.writable = False
        self.awaiting_access = False
        self.epoch = 0
        self.claim = {"session_id": ref["session_id"], "block_ids": [ref["block_id"]]}
        self.requested = False
        self.owner = "free"
        self.theme = self.applied = None
        self.changes = asyncio.Event()
        rex.on_event = self.event

    def ownership(self, value):
        self.owner = (
            "free" if not value else "self" if value == self.rex.client_id else "other"
        )
        if self.owner != "self":
            self.applied = None
        self.changes.set()

    def event(self, event):
        if event.get("type") == "session_event":
            event = event["payload"]["event"]
        info = event.get("payload", {})
        if (
            event.get("type") == "block_owner_changed"
            and info.get("block_id") == self.ref["block_id"]
        ):
            self.ownership(info.get("owner"))

    async def release(self, *, force=False):
        if self.requested or self.owner == "self" or force:
            result = await self.rex.call("session.disown_block", **self.claim)
            self.requested = False
            self.ownership(result["blocks"][0].get("owner"))

    async def interrupt(self):
        self.writable = self.ready = False
        self.awaiting_access = True
        self.epoch += 1
        self.theme = None
        await self.ws.send_json({"type": "interrupted"})
        await self.release()

    async def access(self, msg):
        # An access request queued before a data interruption cannot confer
        # input permission on the recovered stream.
        if not self.ready or msg.get("epoch", 0) != self.epoch:
            return
        self.awaiting_access = False
        self.writable = msg.get("enabled") is True
        if not self.writable:
            self.theme = None
            await self.release()
            if self.awaiting_access:
                return
        await self.ws.send_json({"type": "access", "writable": self.writable})

    async def resize(self, msg):
        cols, rows = msg.get("cols"), msg.get("rows")
        if not (
            type(cols) is int
            and type(rows) is int
            and 10 <= cols <= 600
            and 3 <= rows <= 240
        ):
            raise ValueError("size")
        state = await self.rex.call(
            "session.own_block",
            **self.claim,
            mode="take" if msg["type"] == "take" else "request",
        )
        self.requested = True
        self.ownership(state["blocks"][0].get("owner"))
        if not self.writable:
            await self.release()
            return
        if self.owner != "self":
            # Leave the queue. An ordinary fit must not take over later.
            await self.release()
            await self.ws.send_json({"type": "occupied"})
            return
        await self.rex.call(
            TERM + ".resize", **self.ref, args={"columns": cols, "rows": rows}
        )

    def set_theme(self, scheme):
        if scheme is None:
            self.theme = None
            return
        if scheme not in ("dark", "light"):
            raise ValueError("theme")
        self.theme = {
            "scheme": scheme,
            "background": "#191a1e" if scheme == "dark" else "#ffffff",
            "foreground": "#e4e5ea" if scheme == "dark" else "#272933",
        }
        self.changes.set()

    async def ownership_events(self):
        while True:
            await self.changes.wait()
            self.changes.clear()
            if not self.ready:
                continue
            await self.ws.send_json({"type": "owner", "value": self.owner})
            # Rex can hand a block back without a resize. Serialize theme
            # writes here so a takeover and a preference change can coalesce.
            palette = self.theme
            if (
                self.owner == "self"
                and self.writable
                and palette
                and palette != self.applied
            ):
                try:
                    await self.rex.call(TERM + ".set_theme", **self.ref, args=palette)
                    if self.owner == "self":
                        self.applied = palette
                except RuntimeError:
                    self.theme = None
                    await self.ws.send_json({"type": "themeUnavailable"})
