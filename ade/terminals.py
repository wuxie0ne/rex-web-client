"""Stable browser identities and lifecycle policy over one private hc session."""

import asyncio
import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import closing
from itertools import islice
from pathlib import Path

from aiohttp import web

import files

from .hc import HcClient

ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
KEY = re.compile(r"[a-zA-Z0-9-]{16,80}")
APP = re.compile(r"[a-zA-Z0-9_.+-]{1,32}")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
DIRECTION = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def _status(raw):
    # OSC 7501 is terminal output. A permission here is just a status label,
    # never an ACP request. Only send bounded, single-line display fields.
    if not isinstance(raw, dict):
        return None
    state = raw.get("state")
    if state not in ("idle", "working", "blocked", "error", "done"):
        return None
    record = {"state": state}
    app, kind, progress = raw.get("app"), raw.get("kind"), raw.get("progress")
    if isinstance(app, str) and APP.fullmatch(app):
        record["app"] = app
    if state == "blocked" and kind in ("permission", "question", "auth"):
        record["kind"] = kind
    if (
        state in ("working", "blocked")
        and type(progress) is int
        and 0 <= progress <= 100
    ):
        record["progress"] = progress
    for key, limit in (("title", 192), ("msg", 2048)):
        value = raw.get(key)
        if (
            isinstance(value, str)
            and len(value) <= limit
            and not CONTROL.search(value)
            and len(value.encode()) <= limit
        ):
            record[key] = DIRECTION.sub("", value)
    return record


def status_records(row):
    """Validate hc snapshots and the same fields received from an ADE host."""
    # hc 0.1.23 keeps the root in status and only named children in records.
    # Preserve this separation on the wire so old gateways still see the root.
    root = _status(row.get("status"))
    result = {"": root} if root else {}
    children = row.get("records")
    if isinstance(children, dict):
        for key, raw in islice(children.items(), 256 - len(result)):
            if not isinstance(key, str) or len(key) > 128:
                continue
            parts = key.split("/")
            if len(parts) > 8 or not all(APP.fullmatch(part) for part in parts):
                continue
            if record := _status(raw):
                result[key] = record
    return result


def name(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 128
    ):
        raise web.HTTPBadRequest(reason="invalid_name")
    return value.strip()


def directory(value):
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or "\0" in value
        or len(value.encode()) > 4095
    ):
        raise web.HTTPBadRequest(reason="invalid_directory")
    if not Path(value).is_dir():
        raise web.HTTPConflict(reason="missing_directory")
    return value


def project(row):
    # Even the argv of a running shell or editor can contain credentials.
    foreground = row.get("foreground") or {}
    labels = row["labels"]
    records = status_records(row)
    status = records.pop("", None)
    return {
        "id": labels["ade.id"],
        "label": labels.get("ade.label") or "Shell",
        "cwd": foreground.get("cwd") or row["cwd"],
        "program": foreground.get("name") or Path(row["argv"][0]).name,
        "title": (row.get("title") or "")[:256],
        "status": status,
        **({"records": records} if records else {}),
        "cols": row["cols"],
        "rows": row["rows"],
        "live": row["state"] == "live",
        "exit_code": row["exit_code"],
    }


def find(rows, tid):
    if not isinstance(tid, str) or tid not in rows:
        raise web.HTTPNotFound(reason="missing_terminal")
    return rows[tid]


class Terminals:
    def __init__(self, socket, state):
        self.socket = socket
        # A parked tab may outlive both its Hub and this host process.
        self.host_instance = str(uuid.uuid4())
        self.lock = asyncio.Lock()
        self.hubs = {}
        # Persist the intent before asking hc to spawn. A transport failure
        # may hide a successful run. The key must never start a second process.
        self.path = state / "terminals.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS launches (key TEXT PRIMARY KEY, id TEXT UNIQUE, digest BLOB, position INTEGER)"
            )
            db.commit()

    async def rows(self, hc):
        items = (await hc.call("terminal.list", all=True))["terminals"]
        # Registry order and membership belong to this ADE host. A different
        # host on the same hc socket may use the same label namespace.
        with closing(sqlite3.connect(self.path)) as db:
            ids = dict.fromkeys(
                row[0]
                for row in db.execute(
                    "SELECT id FROM launches WHERE position IS NOT NULL ORDER BY position"
                )
            )
        rows = {}
        for row in items:
            tid = (row.get("labels") or {}).get("ade.id")
            if isinstance(tid, str) and tid in ids:
                if tid in rows:
                    raise web.HTTPConflict(reason="duplicate_identity")
                rows[tid] = row
        return {key: rows[key] for key in ids if key in rows}

    async def snapshot(self, hc):
        rows = await self.rows(hc)
        return {
            "version": hc.hello["version"],
            "terminals": [project(row) for row in rows.values()],
        }

    def receipt(self, key, rows):
        with closing(sqlite3.connect(self.path)) as db:
            match = db.execute(
                "SELECT id FROM launches WHERE key=? AND position IS NOT NULL", (key,)
            ).fetchone()
        if not match or match[0] not in rows:
            raise web.HTTPNotFound(reason="missing_receipt")
        return project(rows[match[0]])

    async def create(self, hc, rows, data):
        key, argv = data.get("key"), data.get("argv")
        if not isinstance(key, str) or not KEY.fullmatch(key):
            raise web.HTTPBadRequest(reason="invalid_key")
        if argv is not None and not (
            isinstance(argv, list)
            and argv
            and all(isinstance(s, str) and "\0" not in s for s in argv)
        ):
            raise web.HTTPBadRequest(reason="invalid_command")
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
        with closing(sqlite3.connect(self.path)) as db:
            old = db.execute(
                "SELECT id, digest FROM launches WHERE key=?", (key,)
            ).fetchone()
            if old:
                if old[1] != digest or old[0] not in rows:
                    raise web.HTTPConflict(reason="check_previous_launch")
                return project(rows[old[0]])
            if "source" in data:
                source = find(rows, data["source"])
                if (
                    data.get("expected")
                    and source["labels"].get("ade.label") != data["expected"]
                ):
                    raise web.HTTPConflict(reason="changed_label")
            if "label" in data:
                label = name(data["label"])
            else:
                used = {r["labels"].get("ade.label") for r in rows.values()}
                label, n = "Shell", 1
                while label in used:
                    n += 1
                    label = f"Shell {n}"
            cwd = directory(data["cwd"]) if "cwd" in data else None
            tid = str(uuid.uuid4())
            db.execute(
                "INSERT INTO launches SELECT ?, ?, ?, coalesce(max(position),0)+1 FROM launches",
                (key, tid, digest),
            )
            db.commit()
        options = {"argv": argv} if argv else {}
        if cwd:
            options["cwd"] = cwd
        row = await hc.call(
            "terminal.run",
            labels={"ade.id": tid, "ade.label": label},
            size=[100, 30],
            no_parent=True,
            **options,
        )
        return project(row)

    def reorder(self, rows, tid, before):
        if before is not None:
            find(rows, before)
        if before == tid:
            raise web.HTTPBadRequest()
        with closing(sqlite3.connect(self.path)) as db:
            ids = [key for key in rows if key != tid]
            if before and before not in ids:
                raise web.HTTPNotFound()
            ids.insert(ids.index(before) if before else len(ids), tid)
            db.executemany(
                "UPDATE launches SET position=? WHERE id=?", enumerate(ids, 1)
            )
            db.commit()

    async def change(self, hc, data, request):
        rows = await self.rows(hc)
        files.require_authorized(request)
        action = data.get("action")
        if action == "create":
            if str(data.get("key", "")).startswith("review-check-"):
                raise web.HTTPBadRequest(reason="invalid_key")
            return await self.create(hc, rows, data)
        tid = data.get("id")
        row = find(rows, tid)
        address = row["address"]
        if action == "move" and "before" in data:
            self.reorder(rows, tid, data["before"])
            # Publish a normal hc metadata event to wake subscribers.
            await hc.call(
                "terminal.label",
                terminal=address,
                labels={"ade.order": uuid.uuid4().hex},
            )
            return {"id": tid}
        label = row["labels"].get("ade.label")
        if not label or label != data.get("expected"):
            raise web.HTTPConflict(reason="changed_label")
        if action == "rename":
            await hc.call(
                "terminal.label",
                terminal=address,
                labels={"ade.label": name(data.get("label"))},
            )
        elif action == "destroy" and label == data.get("confirm"):
            if row["state"] == "live":
                await hc.call("terminal.kill", terminal=address)
            await hc.call("terminal.rm", terminal=address)
            with closing(sqlite3.connect(self.path)) as db:
                db.execute("UPDATE launches SET position=NULL WHERE id=?", (tid,))
                db.commit()
        else:
            raise web.HTTPBadRequest()
        return {"id": tid}

    async def api(self, request):
        async with HcClient(self.socket) as hc:
            if request.method == "GET":
                return web.json_response(await self.snapshot(hc))
            try:
                data = await request.json()
            except ValueError:
                raise web.HTTPBadRequest()
            if not isinstance(data, dict):
                raise web.HTTPBadRequest()
            async with self.lock:
                return web.json_response(await self.change(hc, data, request))

    async def events(self, request):
        ws = web.WebSocketResponse(heartbeat=20, compress=False, max_msg_size=128)
        async with HcClient(self.socket) as hc:
            stream = await hc.subscribe()
            stream.info.pop("terminals", None)
            await ws.prepare(request)
            dirty = asyncio.Event()
            dirty.set()

            async def listen():
                async for _ in stream:
                    dirty.set()

            async def send():
                previous = None
                while not ws.closed:
                    try:
                        await asyncio.wait_for(dirty.wait(), timeout=30)
                    except TimeoutError:
                        pass
                    dirty.clear()
                    data = await self.snapshot(hc)
                    if data != previous:
                        await ws.send_json(data)
                        previous = data
                    await asyncio.sleep(0.12)

            jobs = [asyncio.create_task(fn()) for fn in (listen, send, ws.receive)]
            try:
                await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
                await ws.close()
        return ws

    async def target(self, request):
        tid = request.match_info["id"]
        async with HcClient(self.socket) as hc:
            row = find(await self.rows(hc), tid)
            if request.match_info["op"] in ("snapshot", "capture"):
                # hc 0.1.23 scrolls full-screen apps via PTY input for any
                # positive history request. An app may switch screens at
                # any time. Only a finished hc ID on this connection is
                # immutable. Keep the old route passive for older gateways.
                finished = row["state"] == "finished"
                capture = await hc.call(
                    "terminal.read",
                    terminal=row["address"],
                    lines=2000 if finished else 0,
                )
                return web.json_response(
                    {
                        "text": capture["text"],
                        "scope": "history" if finished else "screen",
                        "complete": finished and capture["complete"],
                    }
                )
            if row["state"] != "live":
                raise web.HTTPGone(reason="terminal_exited")
        from .stream import Hub

        if tid not in self.hubs:

            def discard(hub):
                if self.hubs.get(tid) is hub:
                    del self.hubs[tid]

            self.hubs[tid] = Hub(
                self.socket,
                row["address"],
                tid,
                host_instance=self.host_instance,
                image_root=self.path.parent / "attachments",
                on_idle=discard,
            )
        return await self.hubs[tid].serve(request)

    async def shutdown(self, app):
        await asyncio.gather(*(hub.shutdown() for hub in self.hubs.values()))


def install(app, socket, state):
    terminals = Terminals(socket, state)
    app.router.add_get("/v1/terminals", terminals.api)
    app.router.add_post("/v1/terminals", terminals.api)
    app.router.add_get("/v1/terminals/events", terminals.events)
    app.router.add_get(
        "/v1/terminals/{id}/{op:stream|snapshot|capture}", terminals.target
    )
    app.on_shutdown.append(terminals.shutdown)
    return terminals
