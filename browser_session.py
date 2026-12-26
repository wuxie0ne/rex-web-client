"""Browser login leases shared by API handlers and long-lived streams."""

from aiohttp import web

AUTHORIZED = web.RequestKey("authorized")
STREAM = web.RequestKey("stream", web.WebSocketResponse)


def require_authorized(request):
    """Recheck the original login after waiting, before committing new work."""
    if not request[AUTHORIZED]():
        raise web.HTTPUnauthorized()
