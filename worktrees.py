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


async def _review_git(cwd, *args, error="review_range", limit=16384, data=None):
    code, out = await git_review.run_git(
        "--no-replace-objects",
        "-C",
        cwd,
        "-c",
        "core.hooksPath=/dev/null",
        *args,
        limit=limit,
        data=data,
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
    result = _Checkout(*fields[1:])
    if result.private != result.common:
        # A registered directory can still point at a different registered
        # worktree's index. Git's backlink can be absolute or relative.
        try:
            fd = os.open(
                Path(result.private, "gitdir"),
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            )
            try:
                path = os.fsdecode(os.read(fd, 4096))
            finally:
                os.close(fd)
        except OSError:
            raise ReviewError("review_worktree") from None
        owner = os.path.normpath(os.path.join(result.private, path.rstrip("\r\n")))
        if owner != os.path.join(cwd, ".git"):
            raise ReviewError("review_worktree")
    return result


async def _registered(source, *others):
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
    if any(b"worktree " + os.fsencode(c) not in entries for c in (source, *others)):
        raise ReviewError("review_worktree")


async def _linked(source, author, cwd):
    other = await _checkout(cwd)
    if (
        not os.path.samefile(author.common, other.common)
        or os.path.samefile(author.private, other.private)
        or os.path.samefile(source, cwd)
    ):
        raise ReviewError("review_worktree")
    return other


async def _commits(source, base, head):
    # A detached check can outlive either original checkout's HEAD. Verify
    # both object identities, including their full length and unpeeled type.
    if (
        not isinstance(base, str)
        or not git_review.COMMIT.fullmatch(base)
        or not isinstance(head, str)
        or not git_review.COMMIT.fullmatch(head)
        or base == head
        or len(base) != len(head)
    ):
        raise ReviewError("review_range")
    objects = await _review_git(
        source,
        "cat-file",
        "--batch-check=%(objectname) %(objecttype)",
        data=f"{base}\n{head}\n".encode(),
    )
    if objects != f"{base} commit\n{head} commit\n".encode():
        raise ReviewError("review_range")
    await _review_git(source, "merge-base", "--is-ancestor", base, head)


async def _dirty(cwd, head):
    # Ignored build products can remain. This observes Git status without
    # locking the checkout against writers.
    changes = await _review_git(
        cwd,
        f"--attr-source={head}",
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        "--ignore-submodules=none",
        error="review_unavailable",
        limit=0,
    )
    return bool(changes)


async def _clean(cwd, head):
    if await _dirty(cwd, head):
        raise ReviewError("review_dirty")


async def review_range(source, worker, base, head):
    """Observe two clean linked checkouts. No lock persists into the agent turn."""
    if not git_review.COMMIT.fullmatch(base) or (
        head is not None and not git_review.COMMIT.fullmatch(head)
    ):
        raise ReviewError("review_range")
    try:
        async with asyncio.timeout(12):
            author = await _checkout(source)
            reviewer = await _linked(source, author, worker)
            await _registered(source, worker)
            commit = author.head
            if reviewer.head != commit or head not in (None, commit):
                raise ReviewError("review_range")
            await _commits(source, base, commit)
            for cwd in (source, worker):
                await _clean(cwd, commit)
            if await _checkout(source) != author or await _checkout(worker) != reviewer:
                raise ReviewError("review_range")
    except OSError:
        raise ReviewError("review_unavailable") from None
    return {"base": base, "head": commit, "source": source, "worker": worker}


def _root_identity(path):
    if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
        raise ReviewError("review_worktree")
    if os.path.realpath(path) != path or not Path(path).name:
        raise ReviewError("review_worktree")
    try:
        info = os.stat(path)
    except FileNotFoundError:
        raise ReviewError("review_missing") from None
    return info.st_dev, info.st_ino


async def review_changes(source, start, previous):
    """Inspect the author's current commit without touching a reviewer checkout."""

    async def comparable(base, head):
        if head == previous:
            return False
        try:
            await _commits(source, base, head)
        except ReviewError as exc:
            # A rewrite or a pruned commit can invalidate just one range.
            if str(exc) != "review_range":
                raise
            return False
        return True

    try:
        async with asyncio.timeout(12):
            identity = _root_identity(source)
            author = await _checkout(source)
            await _registered(source)
            head = author.head
            incremental = await comparable(previous, head)
            full = await comparable(start, head)
            dirty = await _dirty(source, head)
            await _registered(source)
            if await _checkout(source) != author or _root_identity(source) != identity:
                raise ReviewError("review_range")
    except OSError:
        raise ReviewError("review_unavailable") from None
    return {
        "source": source,
        "start": start,
        "previous": previous,
        "head": head,
        "incremental": incremental,
        "full": full,
        "dirty": dirty,
    }


async def inspect_record(source, base, head, cwd):
    """Observe a recorded range and checkout without authorizing another run."""

    async def checkout_state(tree):
        if tree.head != head:
            return "review_moved"
        try:
            await _clean(cwd, head)
        except ReviewError as exc:
            # Even a dirty checkout needs the final root and backlink checks.
            return str(exc)
        return "ready"

    async def inspect(path, author=None):
        try:
            # Give each root its own budget. A missing or stalled author must
            # not prevent reading the recorded commits from the check folder.
            async with asyncio.timeout(12):
                identity = _root_identity(path)
                tree = (
                    await _linked(source, author, path)
                    if author
                    else await _checkout(path)
                )
                await _registered(path)
                await _commits(path, base, head)
                state = await checkout_state(tree) if path == cwd else "ready"
                if await _checkout(path) != tree or _root_identity(path) != identity:
                    raise ReviewError("review_worktree")
                return state, tree
        except ReviewError as exc:
            return str(exc), None
        except OSError:
            return "review_unavailable", None

    if source == cwd:
        checkout, tree = await inspect(cwd)
        original = "ready" if tree else checkout
    else:
        original, author = await inspect(source)
        checkout, tree = await inspect(cwd, author)
    readable = checkout in ("ready", "review_dirty", "review_moved")
    return {
        "source": original,
        "checkout": checkout,
        "head": tree.head if readable else None,
    }


async def check_checkout(source, base, head, cwd):
    """Check the requested revision at the execution root, even if the author moved on."""
    try:
        async with asyncio.timeout(12):
            roots = {path: _root_identity(path) for path in (source, cwd)}
            author = await _checkout(source)
            target = author if source == cwd else await _linked(source, author, cwd)
            await _registered(source, cwd)
            if target.head != head:
                raise ReviewError("review_range")
            await _commits(source, base, head)
            await _clean(cwd, head)
            if any(
                _root_identity(path) != identity for path, identity in roots.items()
            ):
                raise ReviewError("review_worktree")
            if await _checkout(cwd) != target:
                raise ReviewError("review_range")
    except OSError:
        raise ReviewError("review_unavailable") from None


async def prepare_checkout(source, base, head, cwd, *, authorize):
    """Create one explicitly requested detached checkout. Leave it for inspection."""
    try:
        async with asyncio.timeout(12):
            identity = _root_identity(source)
            if not isinstance(cwd, str) or not re.fullmatch(
                re.escape(source) + r"-check-[0-9a-f]{12}", cwd
            ):
                raise ReviewError("review_worktree")
            if os.path.lexists(cwd):
                raise ReviewError("review_exists")
            await _checkout(source)
            await _registered(source)
            await _commits(source, base, head)
            if _root_identity(source) != identity:
                raise ReviewError("review_worktree")
    except OSError:
        raise ReviewError("review_unavailable") from None

    if authorize() is False:
        raise web.HTTPForbidden()
    # Git accepts pre-existing empty directories. Reserve the exact path
    # atomically so even a concurrent request cannot adopt one.
    try:
        os.mkdir(cwd, mode=0o700)
    except FileExistsError:
        raise ReviewError("review_exists") from None
    except OSError:
        raise ReviewError("review_create") from None
    try:
        code, _ = await git_review.run_git(
            "--no-replace-objects",
            "-C",
            source,
            "-c",
            "core.hooksPath=/dev/null",
            "worktree",
            "add",
            "--detach",
            "--",
            cwd,
            head,
            timeout=60,
        )
    except OSError:
        raise ReviewError("review_uncertain") from None
    if code is None:
        raise ReviewError("review_uncertain")
    if code:
        raise ReviewError("review_create")
    await check_checkout(source, base, head, cwd)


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
