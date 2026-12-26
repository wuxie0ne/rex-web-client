"""Upgrade and roll back a private gateway while its execution host stays live."""

import tempfile
import unittest
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, CookieJar

from tests import gateway
from tests.ade_fixture import host_at, studio_workspace
from tests.hc_fixture import isolated_hc
from tests.test_tasks import task


@asynccontextmanager
async def signed_in(binary, state, socket):
    with patch.object(gateway, "BINARY", binary):
        async with (
            studio_workspace(state, socket) as origin,
            ClientSession(
                origin,
                headers={"Origin": origin},
                cookie_jar=CookieJar(unsafe=True),  # private loopback IP
                raise_for_status=True,
            ) as client,
        ):
            async with client.post("/api/login", data=await gateway.login_code()):
                pass
            yield client


class GatewayMigration(unittest.IsolatedAsyncioTestCase):
    async def test_live_terminal_layout_and_task_survive_upgrade_and_rollback(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        hc = await self.enterAsyncContext(isolated_hc())
        socket = await self.enterAsyncContext(host_at(root / "host", hc))
        state = root / "standalone"
        async with signed_in("python", state, socket) as client:
            create = {
                "action": "create",
                "key": str(uuid.uuid4()),
                "label": "Migration",
                "cwd": str(root),
            }
            created = await (
                await client.post("/api/studio/sessions", json=create)
            ).json()
            ids = {key: created[key] for key in ("session_id", "block_id")}
            target = {"host": "studio", "label": create["label"], **ids}
            tab = {"id": "one", "name": "Before", "layout": {"target": target}}
            groups = [{"id": "unassigned", "members": [], "tabs": [tab]}]
            entry = task(targets=[target])
            await client.post(
                "/api/workspaces", json={"revision": 0, "workspaces": groups}
            )
            await client.post("/api/tasks", json=entry)

        async def verify(client, revision):
            rows = await (await client.get("/api/studio/sessions")).json()
            self.assertEqual([row["session_id"] for row in rows], [ids["session_id"]])
            cwd = await (await client.get("/api/studio/cwd", params=ids)).json()
            self.assertEqual(cwd["cwd"], str(root))
            layout = await (await client.get("/api/workspaces")).json()
            self.assertEqual(layout, {"revision": revision, "workspaces": groups})
            tasks = await (await client.get("/api/tasks")).json()
            self.assertEqual(tasks["revision"], revision)
            self.assertEqual(list(tasks["tasks"]), [entry["id"]])
            record = tasks["tasks"][entry["id"]]
            self.assertEqual(record["version"], revision)
            self.assertEqual(record["targets"], [target])
            self.assertEqual(record["stage"], entry["stage"])

        async with signed_in(gateway.ROOT / "dist/portico", state, socket) as client:
            await verify(client, 1)
            tab["name"] = "After"
            entry.update(stage="review", version=1)
            await client.post(
                "/api/workspaces", json={"revision": 1, "workspaces": groups}
            )
            await client.post("/api/tasks", json=entry)
            await verify(client, 2)

        async with signed_in("python", state, socket) as client:
            await verify(client, 2)
