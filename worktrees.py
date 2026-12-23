"""Validate the selected commit on the execution host before creating a sibling checkout."""

import os
import re
from pathlib import Path

from aiohttp import web

import files
import git_review


async def repository(directory):
    code, out = await git_review.run_git(
        "-C", directory, "rev-parse", "--show-toplevel", "HEAD"
    )
    if code != 0:
        raise web.HTTPBadRequest(text="请选择有提交记录的 Git 仓库")
    path, _, base = out.decode("utf-8", "replace").rstrip("\n").rpartition("\n")
    if not path.startswith("/") or not git_review.COMMIT.fullmatch(base):
        raise web.HTTPBadRequest()
    return {"root": path, "base": base}


async def repo_info(request):
    if endpoint := files.remote(request):
        from ade.proxy import forward

        return await forward(request, endpoint, "task-repo")
    files.command(request)
    try:
        directory = git_review.directory(request.query.get("path", ""))
    except ValueError:
        raise web.HTTPBadRequest()
    return web.json_response(await repository(directory))


async def destination(cwd, base, branch, label):
    if (
        not isinstance(cwd, str)
        or not cwd.startswith("/")
        or "\0" in cwd
        or not isinstance(label, str)
        or not re.fullmatch("ade-[a-f0-9]{8}(-[0-9]+)?", label)
        or not isinstance(branch, str)
        or not 0 < len(branch) <= 128
        or branch.startswith("-")
        or "@{" in branch
        or "\0" in branch
    ):
        raise web.HTTPBadRequest()
    code, _ = await git_review.run_git("check-ref-format", "--branch", branch)
    if code != 0:
        raise web.HTTPBadRequest(text="分支名称无效")
    repo = await repository(cwd)
    if base != repo["base"] or repo["root"] != cwd:
        raise web.HTTPConflict(text="仓库已变化，请重新检查")
    root = Path(cwd)
    if not root.name:
        raise web.HTTPBadRequest()
    dest = root.with_name(root.name + "-" + label)
    if os.path.lexists(dest):
        raise web.HTTPConflict(text="工作树目录已存在")
    return str(dest)


async def create(source, branch, cwd, base):
    # Git will refuse an existing branch. Leave partial work for inspection.
    code, _ = await git_review.run_git(
        "-C",
        source,
        "-c",
        "core.hooksPath=/dev/null",
        "worktree",
        "add",
        "-b",
        branch,
        "--",
        cwd,
        base,
        timeout=60,
    )
    return code == 0


async def handle(request):
    try:
        data = await request.json()
        if not isinstance(data, dict) or data.keys() != {
            "cwd",
            "base",
            "branch",
            "label",
            "create",
        }:
            raise web.HTTPBadRequest()
        execute = data.pop("create")
        cwd = await destination(**data)
    except (TypeError, ValueError):
        raise web.HTTPBadRequest()
    if execute is True:
        return web.json_response(
            {"created": await create(data["cwd"], data["branch"], cwd, data["base"])}
        )
    return web.json_response({"cwd": cwd})
