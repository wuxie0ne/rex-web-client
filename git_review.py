"""List worktree paths and review changes on the selected Git host."""

import asyncio
import os
import re
import stat
from contextvars import ContextVar
from itertools import chain

from aiohttp import web

import file_worker
import files

COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
DIFF_LIMIT = 256 * 1024
DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames")
MAX_FILES = 500
PATH_LIMIT = 2 << 20
MAX_PATHS = 20_000
# Only the host serving this request selects a Git binary. Neither terminal
# children nor a different host in the same process inherit a changed PATH.
GIT_BINARY = ContextVar("git_binary", default="git")

# Git hooks export repository bindings which override the user's selected
# working directory, even with git -C. Keep ordinary user configuration.
REPO_ENV = {
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
    "GIT_SHALLOW_FILE",
    "GIT_GRAFT_FILE",
    "GIT_QUARANTINE_PATH",
    "GIT_ICASE_PATHSPECS",
    "GIT_GLOB_PATHSPECS",
    "GIT_NOGLOB_PATHSPECS",
}


async def run_git(*args, timeout=5, data=None, limit=4 << 20):
    # Disable implicit index refreshes and pathspec magic for literal filenames
    # such as "[v1]" or ":(glob)*". Keep a large diff off the service heap.
    try:
        env = {k: v for k, v in os.environ.items() if k not in REPO_ENV}
        env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
        proc = await asyncio.create_subprocess_exec(
            GIT_BINARY.get(),
            "--no-optional-locks",
            "--literal-pathspecs",
            "-c",
            # Older Git interprets "false" as the path of a monitor hook.
            "core.fsmonitor=",
            *args,
            stdin=asyncio.subprocess.PIPE
            if data is not None
            else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
        )
    except FileNotFoundError:
        return None, b""
    try:
        async with asyncio.timeout(timeout):
            if data is not None:
                proc.stdin.write(data)
                proc.stdin.close()
            buf = bytearray()
            while chunk := await proc.stdout.read(65536):
                buf.extend(chunk)
                if len(buf) > limit:
                    # The prefix is useful for display, never as a complete diff.
                    return 0, bytes(buf[: limit + 1])
            return await proc.wait(), bytes(buf)
    except TimeoutError:
        return None, b""
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.communicate()


def directory(path):
    file_worker.validate(path)
    target = os.path.realpath(os.path.expanduser(path or "~"))
    if target.split("/")[1] in ("proc", "sys", "dev"):
        raise web.HTTPForbidden()
    if not os.path.exists(target):
        raise web.HTTPNotFound()
    return os.path.dirname(target) if os.path.isfile(target) else target


def validate_relative(rel):
    file_worker.validate(rel)
    if not rel or rel.startswith("/") or rel.split("/")[0] == ".git":
        raise ValueError


def safe_path(root, rel):
    validate_relative(rel)
    full = os.path.join(root, rel)
    if os.path.realpath(full) != full:
        raise web.HTTPForbidden()
    try:
        if not stat.S_ISREG(os.lstat(full).st_mode):
            raise web.HTTPForbidden()
    except FileNotFoundError:
        pass
    return full


def stamp(path):
    try:
        return file_worker.identity(os.lstat(path))
    except FileNotFoundError:
        return "missing"
    except OSError:
        return None


def review_text(full):
    # A checkout can change while the review is open. Pin the inode using
    # the same boundaries as the file preview before reading any content.
    try:
        root = os.open("/", os.O_PATH | os.O_DIRECTORY)
        try:
            fd = file_worker.confined(
                root,
                full.lstrip("/"),
                os.O_PATH,
                file_worker.RESOLVE_BENEATH | file_worker.RESOLVE_NO_SYMLINKS,
            )
        finally:
            os.close(root)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > file_worker.LIMIT:
                return None
            with open("/proc/self/fd/" + str(fd), "rb") as source:
                preview = file_worker.preview_data(source.read(file_worker.LIMIT + 1))
                return None if preview["truncated"] else preview["text"]
        finally:
            os.close(fd)
    except FileNotFoundError:
        return ""
    except OSError:
        return None


def entries(root, tracked, others):
    result = []
    seen = set()
    for xy, path in chain(tracked, others):
        rel = path.decode("utf-8", "replace")
        if not rel or rel in seen:
            continue
        if len(result) == MAX_FILES:
            return result, True
        seen.add(rel)
        result.append(
            {
                "path": rel,
                "status": xy,
                "staged": len(xy) == 2 and xy[0] not in (" ", "?"),
                "unstaged": len(xy) == 1 or xy[1] != " ",
                "stamp": stamp(os.path.join(root, rel)),
            }
        )
    return result, False


def collect_paths(root, names, raw, budget):
    # run_git can stop anywhere, even in a UTF-8 sequence. Only consume
    # complete NUL-delimited names. Opening a result via the file worker
    # checks the current inode and rejects links without statting this list.
    start = 0
    while start < len(raw):
        end = raw.find(b"\0", start, budget)
        if end == -1:
            return True
        name = raw[start:end]
        start = end + 1
        try:
            rel = name.decode()
            validate_relative(rel)
            file_worker.validate(os.path.join(root, rel))
        except ValueError:
            continue
        if rel not in names and len(names) == MAX_PATHS:
            return True
        names[rel] = None
    return False


async def working_files(root):
    # A combined ls-files prints untracked paths first. Give tracked files
    # priority and bound the slower directory walk independently.
    git = ("-C", root, "ls-files", "-z")
    code, raw = await run_git(*git, "--cached", limit=PATH_LIMIT)
    if code != 0:
        raise web.HTTPServiceUnavailable()
    names = {}
    truncated = await asyncio.to_thread(collect_paths, root, names, raw, PATH_LIMIT)
    left = PATH_LIMIT - len(raw)
    if truncated or left <= 0 or len(names) == MAX_PATHS:
        return {"items": list(names), "truncated": True}
    code, raw = await run_git(
        *git, "--others", "--exclude-standard", timeout=2, limit=left
    )
    truncated = code != 0 or await asyncio.to_thread(
        collect_paths, root, names, raw, left
    )
    return {"items": list(names), "truncated": truncated}


async def status(root, base):
    async def read(*args):
        code, result = await run_git("-C", root, *args)
        if code != 0:
            raise web.HTTPServiceUnavailable()
        return result

    branch = (await read("branch", "--show-current")).decode("utf-8", "replace").strip()
    if base:
        # Compare the working tree directly with the previewed commit. A
        # completed agent may already have committed every tracked file.
        raw = (await read(*DIFF, "--name-status", "-z", base, "--")).split(b"\0")
        tracked = ((xy.decode("ascii"), name) for xy, name in zip(raw[::2], raw[1::2]))
        extra = await read("ls-files", "--others", "--exclude-standard", "-z")
        others = (("??", name) for name in extra.split(b"\0"))
    else:
        raw = await read("status", "--no-renames", "--porcelain=v1", "-z", "-uall")
        tracked = (
            (row[:2].decode("ascii"), row[3:])
            for row in raw.split(b"\0")
            if len(row) >= 4
        )
        others = ()
    items, truncated = await asyncio.to_thread(entries, root, tracked, others)
    return {"branch": branch, "items": items, "truncated": truncated}


async def diff(root, rel, base, previous):
    full = safe_path(root, rel)
    before = stamp(full)

    async def read(*args, data=None):
        code, text = await run_git(
            "-C", root, *DIFF, *args, data=data, limit=DIFF_LIMIT
        )
        if code not in ((0, 1) if "--no-index" in args else (0,)):
            raise web.HTTPServiceUnavailable()
        return text

    if previous is not None:
        path = os.devnull if before == "missing" else "./" + rel
        text = await read("--no-index", "--", "-", path, data=previous)
    else:
        if base is None:
            # Pin the object used by this patch. HEAD can move between the
            # lookup and diff, and a saved comparison must reopen the same base.
            code, oid = await run_git("-C", root, "rev-parse", "--verify", "-q", "HEAD")
            if code == 1:
                # An unborn branch has no HEAD. Use the empty tree for added files.
                code, oid = await run_git(
                    "-C", root, "hash-object", "-t", "tree", "--stdin", data=b""
                )
            base = oid.decode("ascii", "replace").strip()
            if code != 0 or not COMMIT.fullmatch(base):
                raise web.HTTPServiceUnavailable()
        text = await read(base, "--", rel)
        if not text and before != "missing":
            code, extra = await run_git(
                "-C",
                root,
                "ls-files",
                "--others",
                "--exclude-standard",
                "-z",
                "--",
                rel,
            )
            if code == 0 and extra:
                text = await read("--no-index", "--", os.devnull, "./" + rel)
    snapshot = (
        await asyncio.to_thread(review_text, full)
        if text or previous is not None
        else None
    )
    if stamp(full) != before:
        raise web.HTTPConflict()
    return {
        "file": rel,
        **({"base": base} if previous is None else {}),
        "diff": text[:DIFF_LIMIT].decode("utf-8", "replace"),
        "truncated": len(text) > DIFF_LIMIT,
        "stamp": before,
        "snapshot": snapshot,
    }


def validate_comparison(request, action):
    query = request.query
    required = {"path", "base", "head"}
    if action == "git-diff":
        required.add("file")
    if (
        request.method != "GET"
        or len(query) != len(required)
        or set(query) != required
        or not query["path"].startswith("/")
        or not COMMIT.fullmatch(query["base"])
        or not COMMIT.fullmatch(query["head"])
    ):
        raise web.HTTPBadRequest()
    try:
        file_worker.validate(query["path"])
        if "file" in query:
            validate_relative(query["file"])
    except ValueError:
        raise web.HTTPBadRequest()


async def compare(root, base, head, rel):
    git = ("--no-replace-objects", "-C", root)
    # A hex string can also name a tag, tree, or abbreviated SHA-256 object.
    # Check both full identities and types before passing them to diff.
    code, objects = await run_git(
        *git,
        f"--attr-source={head}",
        "cat-file",
        "--batch-check=%(objectname) %(objecttype)",
        data=f"{base}\n{head}\n".encode(),
    )
    if code == 129:  # Git usage error on versions without --attr-source.
        raise web.HTTPNotImplemented()
    if code != 0:
        raise web.HTTPServiceUnavailable()
    if objects != f"{base} commit\n{head} commit\n".encode():
        raise web.HTTPConflict()

    # Even a two-commit diff normally reads the live .gitattributes. Require
    # Git 2.41+ to pin it to the reviewed commit. The configured attributes
    # and ordering files may themselves point into the working directory.
    options = (
        *git,
        f"--attr-source={head}",
        "-c",
        f"core.attributesFile={os.devnull}",
        "--no-literal-pathspecs",
        *DIFF,
        f"-O{os.devnull}",
        "--ignore-submodules=none",
        "--submodule=short",
        "--full-index",
    )
    if rel is not None:
        # A literal path also matches its descendants. Exclude those even if
        # the commit replaces a file with a directory of the same name.
        code, text = await run_git(
            *options,
            base,
            head,
            "--",
            ":(literal)" + rel,
            ":(exclude,literal)" + rel + "/",
            limit=DIFF_LIMIT,
        )
        if code != 0:
            raise web.HTTPServiceUnavailable()
        return {
            "file": rel,
            "diff": text[:DIFF_LIMIT].decode("utf-8", "replace"),
            "truncated": len(text) > DIFF_LIMIT,
        }

    code, raw = await run_git(*options, "--name-status", "-z", base, head, "--")
    if code != 0:
        raise web.HTTPServiceUnavailable()
    fields = raw.split(b"\0", MAX_FILES * 2)
    truncated = bool(fields.pop())
    items = []
    for status, name in zip(fields[::2], fields[1::2]):
        try:
            path = name.decode()
            validate_relative(path)
        except ValueError:
            # An unrepresentable path must never point at a different file.
            truncated = True
            continue
        items.append({"path": path, "status": status.decode("ascii")})
    return {"items": items, "truncated": truncated}


async def git_request(request):
    action = request.match_info["action"]
    fixed = "head" in request.query or "comparison" in request.match_info
    if action == "git-files":
        path = request.query.get("path", "")
        if len(request.query) != 1 or not path.startswith("/"):
            raise web.HTTPBadRequest()
        try:
            file_worker.validate(path)
        except ValueError:
            raise web.HTTPBadRequest()
    elif fixed:
        validate_comparison(request, action)
    if endpoint := files.remote(request):
        from ade.proxy import forward

        return await forward(request, endpoint, action)
    files.command(request)
    base = request.query.get("base")
    if base is not None and not COMMIT.fullmatch(base):
        raise web.HTTPBadRequest()
    previous = None
    if request.method == "POST":
        previous = await request.clone(client_max_size=file_worker.LIMIT).read()
        if b"\0" in previous:
            raise web.HTTPBadRequest()
    if files.slots.locked():
        raise web.HTTPTooManyRequests()
    async with files.slots:
        try:
            path = request.query.get("path", "")
            cwd = directory(path)
            code, top = await run_git("-C", cwd, "rev-parse", "--show-toplevel")
            if action == "git-files" and code is None:
                raise web.HTTPServiceUnavailable()
            if code != 0 or not top:
                if fixed:
                    raise web.HTTPNotFound()
                return web.json_response({"repo": False, "items": []})
            root = os.path.realpath(top.decode().removesuffix("\n"))
            if action == "git-files":
                file_worker.validate(root)
                if os.path.commonpath((root, cwd)) != root:
                    raise web.HTTPForbidden()
                result = await working_files(root)
            elif fixed:
                if root != path:
                    raise web.HTTPNotFound()
                head = request.query["head"]
                result = await compare(root, base, head, request.query.get("file"))
                result.update(base=base, head=head)
            elif action == "git-status":
                result = await status(root, base)
            else:
                result = await diff(root, request.query.get("file", ""), base, previous)
        except ValueError:
            raise web.HTTPBadRequest()
        return web.json_response({"repo": True, "root": root, **result})


def register(app):
    app.router.add_get(
        "/api/{host}/files/{action:git-files|git-status|git-diff}",
        git_request,
        allow_head=False,
    )
    app.router.add_post("/api/{host}/files/{action:git-diff}", git_request)
