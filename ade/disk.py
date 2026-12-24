"""Disk and Git run on the host with the same account as its terminals."""

from aiohttp import web

import files
import git_review
import worktrees


async def write(request):
    ws = web.WebSocketResponse(max_msg_size=262145, compress=False)
    if files.slots.locked():
        raise web.HTTPTooManyRequests()
    await ws.prepare(request)
    try:
        await files.receive_upload(ws, files.LOCAL, lambda: not ws.closed)
    finally:
        await ws.close()
    return ws


def install(app):
    app[files.HOST] = True
    app.router.add_get(
        "/v1/files/{action:tree|preview|download}", files.file_request, allow_head=False
    )
    app.router.add_post("/v1/files/{action:save|rename|delete}", files.file_request)
    app.router.add_get("/v1/files/write", write, allow_head=False)
    app.router.add_get(
        "/v1/files/{action:git-files|git-status|git-diff}",
        git_review.git_request,
        allow_head=False,
    )
    app.router.add_get(
        "/v1/files/{comparison:commits}/{action:git-status|git-diff}",
        git_review.git_request,
        allow_head=False,
    )
    app.router.add_post("/v1/files/{action:git-diff}", git_review.git_request)
    app.router.add_get("/v1/files/task-repo", worktrees.repo_info, allow_head=False)
    app.router.add_post("/v1/worktree", worktrees.handle)
