"""Validate checkouts on the execution host for creation and fixed-range reviews."""

import asyncio
import os
import re
from pathlib import Path
from typing import NamedTuple

from aiohttp import web

import files
import git_review


class ReviewError(Exception):
    """A failed checkout precondition. Never return Git output to the caller."""


class _Checkout(NamedTuple):
    common: str
    private: str
    head: str


async def _review_git(cwd, *args, error="review_range", limit=16384):
    code, out = await git_review.run_git(
        "--no-replace-objects",
        "-C",
        cwd,
        "-c",
        "core.hooksPath=/dev/null",
        *args,
        limit=limit,
    )
    if code is None:
        raise ReviewError("review_unavailable")
    if code == 129 and "--attr-source=HEAD" in args:
        raise ReviewError("review_git")
    if code:
        raise ReviewError(error)
    return out


async def _checkout(cwd):
    out = await _review_git(
        cwd,
        # Check this before relying on NUL-delimited worktree listings.
        "--attr-source=HEAD",
        "rev-parse",
        "--path-format=absolute",
        "--show-toplevel",
        "--git-common-dir",
        "--absolute-git-dir",
        "HEAD^{commit}",
        error="review_worktree",
    )
    fields = os.fsdecode(out).splitlines()
    if (
        len(fields) != 4
        or fields[0] != cwd
        or not git_review.COMMIT.fullmatch(fields[3])
    ):
        raise ReviewError("review_worktree")
    return _Checkout(*fields[1:])


async def _registered(source, worker):
    # A copied .git pointer can pass rev-parse without being the
    # checkout registered for that per-worktree Git directory.
    listing = await _review_git(
        source,
        "worktree",
        "list",
        "--porcelain",
        "-z",
        error="review_worktree",
        limit=1 << 20,
    )
    entries = listing.split(b"\0")[:-1]  # Ignore an incomplete final path.
    if any(b"worktree " + os.fsencode(c) not in entries for c in (source, worker)):
        raise ReviewError("review_worktree")


async def review_range(source, worker, base, head):
    """Observe two clean linked checkouts. No lock persists into the agent turn."""
    if not git_review.COMMIT.fullmatch(base) or (
        head is not None and not git_review.COMMIT.fullmatch(head)
    ):
        raise ReviewError("review_range")
    try:
        async with asyncio.timeout(12):
            author = await _checkout(source)
            reviewer = await _checkout(worker)
            if (
                not os.path.samefile(author.common, reviewer.common)
                or os.path.samefile(author.private, reviewer.private)
                or os.path.samefile(source, worker)
            ):
                raise ReviewError("review_worktree")
            await _registered(source, worker)
            commit = author.head
            if (
                reviewer.head != commit
                or head not in (None, commit)
                or base == commit
                or len(base) != len(commit)
                or await _review_git(source, "cat-file", "-t", base) != b"commit\n"
            ):
                raise ReviewError("review_range")
            await _review_git(source, "merge-base", "--is-ancestor", base, commit)
            for cwd in (source, worker):
                # Require the same attribute source support as the pinned diff.
                if await _review_git(
                    cwd,
                    f"--attr-source={commit}",
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "--untracked-files=all",
                    "--ignore-submodules=none",
                    error="review_unavailable",
                    limit=0,
                ):
                    raise ReviewError("review_dirty")
            if await _checkout(source) != author or await _checkout(worker) != reviewer:
                raise ReviewError("review_range")
    except OSError:
        raise ReviewError("review_unavailable") from None
    return {"base": base, "head": commit, "source": source, "worker": worker}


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
        files.require_authorized(request)
        return web.json_response(
            {"created": await create(data["cwd"], data["branch"], cwd, data["base"])}
        )
    return web.json_response({"cwd": cwd})
