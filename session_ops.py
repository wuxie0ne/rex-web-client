"""Terminal changes routed to the selected ADE execution host."""

from aiohttp import ClientError, web

import files
from ade import gateway
from ade.endpoint import HostError
from machines import REGISTRY


def name(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 128
    ):
        raise web.HTTPBadRequest(text="请输入 1 至 128 个可见字符")
    return value.strip()


async def manage(request):
    h = request.match_info["host"]
    registry = request.app[REGISTRY]
    if not (endpoint := registry.ade.get(h)):
        raise web.HTTPNotFound()
    try:
        # An absolute cwd may fill PATH_MAX before JSON escaping.
        data = await request.clone(client_max_size=32768).json()
    except ValueError:
        raise web.HTTPBadRequest()
    if not request[files.AUTHORIZED]():
        raise web.HTTPUnauthorized()
    # A paired host can be disabled and re-enabled while the body arrives.
    # Even the same address and host ID then belong to a new connection.
    if registry.ade.get(h) is not endpoint:
        raise web.HTTPGone(text="配置已更新，请刷新后重试")
    try:
        return web.json_response(await gateway.change(endpoint, data))
    except HostError as exc:
        if exc.status == 404:
            raise web.HTTPNotFound(text="会话已不存在，请刷新列表")
        if exc.status == 400:
            raise web.HTTPBadRequest(text="请检查终端名称和目录")
        if exc.error == "changed_label":
            raise web.HTTPConflict(text="会话名称已变化，请刷新后再操作")
        raise web.HTTPConflict(text="结果未确认，请先刷新会话列表")
    except (OSError, KeyError, ValueError, IndexError, ClientError):
        raise web.HTTPBadGateway(text="结果未确认，请先刷新会话列表")
