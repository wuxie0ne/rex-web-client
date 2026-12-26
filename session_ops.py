"""Terminal changes routed to the selected ADE execution host."""

from aiohttp import ClientError, web

from ade import gateway
from ade.endpoint import HostError
from ade.selection import recheck, selected


def name(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 128
    ):
        raise web.HTTPBadRequest(text="portico.invalid_session_name")
    return value.strip()


async def manage(request):
    endpoint = selected(request)
    try:
        # An absolute cwd may fill PATH_MAX before JSON escaping.
        data = await request.clone(client_max_size=32768).json()
    except ValueError:
        raise web.HTTPBadRequest()
    recheck(request, endpoint)
    try:
        return web.json_response(await gateway.change(endpoint, data))
    except HostError as exc:
        if exc.status == 404:
            raise web.HTTPNotFound(text="portico.session_missing")
        if exc.status == 400:
            raise web.HTTPBadRequest(text="portico.invalid_terminal")
        if exc.error == "changed_label":
            raise web.HTTPConflict(text="portico.session_changed")
        raise web.HTTPConflict(text="portico.session_uncertain")
    except (OSError, KeyError, ValueError, IndexError, ClientError):
        raise web.HTTPBadGateway(text="portico.session_uncertain")
