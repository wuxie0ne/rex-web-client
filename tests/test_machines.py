"""Exercise authenticated machine edits against the standalone gateway."""

import json
import tempfile
import unittest
from pathlib import Path

from tests.web_client import signed_in_client


class Management(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = root / "data" / "machines.json"
        config = {
            "ade_hosts": {h: {"socket": str(root / h)} for h in ("local", "build")},
            "ade_pair_targets": [],
        }
        self.client, self.headers = await signed_in_client(
            self, self.state.parent, config
        )

    async def view(self):
        async with self.client.get("/api/machines", headers=self.headers) as response:
            self.assertEqual(response.status, 200)
            return await response.json()

    async def post(self, op, *, status=200, **fields):
        if "revision" not in fields:
            fields["revision"] = (await self.view())["revision"]
        async with self.client.post(
            "/api/machines",
            json={"action": op, **fields},
            headers=self.headers,
        ) as response:
            self.assertEqual(response.status, status, op)

    async def test_fixed_hosts(self):
        initial = await self.view()
        self.assertFalse(initial["adePairing"])
        await self.post("pair", status=403)
        for op in ("remove", "disable"):
            await self.post(op, id="build", status=403)
        for host in ("local", "build"):
            await self.post(
                "appearance",
                id=host,
                icon="chip",
                color="rose",
                url="https://ignored.test",
            )
        await self.post(
            "rename",
            id="local",
            label="stale",
            revision=initial["revision"],
            status=409,
        )
        saved = json.loads(self.state.read_text())
        self.assertEqual(list(saved), ["local", "build"])
        for row in saved.values():
            self.assertEqual((row["color"], row["icon"]), ("rose", "chip"))
            self.assertNotIn("url", row)
        before = await self.view()
        for invalid in (
            {"icon": "<svg>"},
            {"color": "url(foo)"},
            {"color": []},
            {"icon": None},
        ):
            await self.post("appearance", id="build", **invalid, status=400)
        # Check the public error mapping once. The registry Go tests exercise
        # competing writers and the in-memory state after a failed replacement.
        self.state.unlink()
        self.state.mkdir()
        await self.post("rename", id="local", label="lost", status=500)
        self.assertEqual(await self.view(), before)
