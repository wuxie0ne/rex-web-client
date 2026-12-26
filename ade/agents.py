"""Bind browser ACP operations to a selected host and verified check records."""

import asyncio

from aiohttp import ClientError, web

from .endpoint import CredentialsRejected, HostError
from .selection import recheck, selected


async def discover_agents(request, endpoint, body):
    # Only the temporary history lookup belongs to this connection. Prompts,
    # restores and decisions must keep their host-side delivery semantics.
    query = asyncio.create_task(endpoint.request("agents", body))
    try:
        while not query.done():
            await asyncio.wait([query], timeout=0.25)
            if not request.transport or request.transport.is_closing():
                raise web.HTTPGone()
        return query.result()
    finally:
        query.cancel()
        await asyncio.gather(query, return_exceptions=True)


async def handle(request, *, evidence):
    host = request.match_info["host"]
    endpoint = selected(request)
    try:
        if request.method == "POST":
            body = await request.clone(client_max_size=128 << 10).json()
            if not isinstance(body, dict):
                raise web.HTTPBadRequest()
            recheck(request, endpoint)
            if body.get("action") == "discover":
                result = await discover_agents(request, endpoint, body)
            elif body.get("action") in ("summarize_checked", "lookup_summary"):
                # The browser names an immutable run. Only the gateway supplies
                # facts about that run, including the host-observed exit code.
                if body.keys() != {
                    "action",
                    "key",
                    "id",
                    "reports",
                    "turn",
                    "check",
                    "note",
                }:
                    raise web.HTTPBadRequest()
                try:
                    body["check"] = evidence(host, body["id"], body["check"])
                except web.HTTPConflict:
                    return web.json_response({"error": "stale"}, status=409)
                result = await endpoint.request("review-summary", body)
            else:
                result = await endpoint.request("agents", body)
        else:
            query = {
                k: request.query[k]
                for k in ("id", "since", "detail_since", "tail")
                if k in request.query
            }
            result = await endpoint.request("agents", **query)
    except CredentialsRejected:
        return web.json_response(
            {"error": "unavailable"}, status=502, headers={"X-ADE-Error": "credentials"}
        )
    except HostError as exc:
        if exc.status in (400, 404, 409, 429, 422, 413, 503):
            return web.json_response({"error": exc.error}, status=exc.status)
        raise web.HTTPBadGateway()
    except (ValueError, RecursionError):
        raise web.HTTPBadRequest()
    except (OSError, ClientError):
        raise web.HTTPBadGateway()
    recheck(request, endpoint)
    return web.json_response(result)
