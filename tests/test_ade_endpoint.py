"""Verify gateway transport reuse and safe Unix listener replacement."""

import tempfile
import unittest
import uuid
from pathlib import Path

from aiohttp import ClientConnectionError, web

from ade.endpoint import IncompatibleHost
from machines import Machines


class LocalEndpoints(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.socket = self.root / "local.sock"
        registry = Machines(
            {"ade_hosts": {"studio": {"socket": str(self.socket)}}},
            self.root / "machines.json",
        )
        await registry.start(None)
        self.addAsyncCleanup(registry.cleanup, None)
        self.endpoint = registry.ade["studio"]
        self.host_id = str(uuid.uuid4())
        self.calls = []

    async def listen(self, host_id):
        instance = str(uuid.uuid4())

        async def reply(request):
            self.calls.append((instance, request.path, request.transport))
            if request.path == "/v1/info":
                return web.json_response(
                    {
                        "host_id": host_id,
                        "instance_id": instance,
                        "server_version": "test",
                        "arch": "test",
                        "protocol_version": 2,
                        "capabilities": [
                            "local_input",
                            "snapshot",
                            "files",
                            "git",
                            "acp",
                            "review_checks",
                        ],
                    }
                )
            if request.method == "POST":
                await request.read()
                # The command arrived but the acknowledgement did not.
                request.transport.abort()
            return web.json_response({"instance": instance})

        app = web.Application()
        app.router.add_route("*", "/v1/{path}", reply)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.2)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.UnixSite(runner, str(self.socket)).start()
        return instance

    async def test_reuse_rebind_and_identity_check(self):
        with self.assertRaises(OSError):
            await self.endpoint.request("agents")
        first = await self.listen(self.host_id)
        for _ in range(2):
            self.assertEqual(await self.endpoint.request("agents"), {"instance": first})
        self.assertEqual(len({transport for _, _, transport in self.calls}), 1)
        old = self.endpoint.connector
        # Leave the original listener alive and replace only the socket path.
        self.socket.unlink()
        second = await self.listen(self.host_id)
        self.assertEqual(await self.endpoint.request("agents"), {"instance": second})
        self.assertTrue(old.closed)
        self.assertEqual(self.endpoint.identity.info["instance_id"], second)
        self.socket.unlink()
        third = await self.listen(str(uuid.uuid4()))
        with self.assertRaises(IncompatibleHost):
            await self.endpoint.request("agents", {"action": "create"})
        self.assertEqual([p for i, p, _ in self.calls if i == third], ["/v1/info"])

    async def test_missing_acknowledgement_never_replays_mutation(self):
        await self.listen(self.host_id)
        await self.endpoint.request("agents")
        with self.assertRaises(ClientConnectionError):
            await self.endpoint.request("terminals", {"action": "create"})
        self.assertEqual([p for _, p, _ in self.calls].count("/v1/terminals"), 1)
        await self.endpoint.close()
        with self.assertRaises(ClientConnectionError):
            await self.endpoint.request("agents")
