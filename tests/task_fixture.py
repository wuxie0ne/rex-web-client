"""Task payloads and controllable host replies over the private HTTP protocol."""

import uuid

from aiohttp import web

from tests.host_client import HostError


def task(**fields):
    return {
        "id": str(uuid.uuid4()),
        "version": 0,
        "title": "Restore connection",
        "goal": "Preserve drafts",
        "archived": False,
        "stage": "active",
        "targets": [],
        **fields,
    }


def target():
    key = str(uuid.uuid4())
    return {
        "host": "build",
        "session_id": "term:" + key,
        "block_id": key,
        "label": "demo",
    }


async def task_socket(case, root, remote):
    """Allow a test to pause or lose a reply without modifying the gateway."""
    info = {
        "host_id": str(uuid.uuid4()),
        "instance_id": str(uuid.uuid4()),
        "protocol_version": 2,
        "server_version": "fixture",
        "arch": "arm64",
        "capabilities": [
            "local_input",
            "snapshot",
            "files",
            "git",
            "acp",
            "review_checks",
        ],
    }

    async def serve(request):
        path = request.match_info["path"]
        if path == "info":
            return web.json_response(info)
        args = [path]
        if request.method == "POST":
            args.append(await request.json())
        try:
            reply = await remote.request(*args, **request.query)
        except HostError as exc:
            return web.json_response({"error": exc.error}, status=exc.status)
        except TimeoutError:
            request.transport.close()
            return web.Response()
        return web.json_response(reply)

    app = web.Application()
    app.router.add_route("*", "/v1/{path:.*}", serve)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
    await runner.setup()
    case.addAsyncCleanup(runner.cleanup)
    socket = root / "tasks.sock"
    await web.UnixSite(runner, str(socket)).start()
    return socket
