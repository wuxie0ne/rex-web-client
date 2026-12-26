"""Bind browser operations to the host registration selected on arrival."""

from aiohttp import web

from browser_session import require_authorized
from machines import REGISTRY


def _lookup(request):
    return request.app[REGISTRY].ade.get(request.match_info["host"])


def selected(request):
    endpoint = _lookup(request)
    if endpoint is None:
        raise web.HTTPNotFound()
    return endpoint


def current(request, endpoint):
    # Re-enabling a paired host creates a new registration, even with the same
    # address and credentials. Work already in flight belongs to the old one.
    return _lookup(request) is endpoint


def recheck(request, endpoint):
    require_authorized(request)
    if not current(request, endpoint):
        raise web.HTTPGone(text="portico.config_changed")
