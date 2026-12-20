"""Run once locally or via SSH stdin. No project imports or shell path expansion."""

import ctypes
import errno
import json
import os
import stat
import sys
import time

HOME = os.path.expanduser("~")
LIMIT = 128 * 1024
RESOLVE_NO_XDEV = 0x01
RESOLVE_NO_SYMLINKS = 0x04
RESOLVE_BENEATH = 0x08


def validate(path):
    if (
        not isinstance(path, str)
        or "\0" in path
        or "\\" in path
        or len(path.encode()) > 4095
    ):
        raise ValueError
    relative = path.removeprefix("/")
    if relative and any(part in ("", ".", "..") for part in relative.split("/")):
        raise ValueError


def confined(parent, path, flags, resolve):
    # Linux openat2 is syscall 437 on arm64 and x86_64.
    if os.uname().machine not in ("aarch64", "x86_64"):
        raise OSError(errno.ENOSYS, "unsupported")
    how = (ctypes.c_uint64 * 3)(flags | os.O_CLOEXEC, 0, resolve)
    result = ctypes.CDLL(None, use_errno=True).syscall(
        437, parent, os.fsencode(path), ctypes.byref(how), ctypes.sizeof(how)
    )
    if result < 0:
        raise OSError(ctypes.get_errno(), "openat2")
    return result


def identity(st):
    # Directory contents may change as the user expands and edits descendants.
    suffix = "" if stat.S_ISDIR(st.st_mode) else f":{st.st_ctime_ns}"
    return f"{st.st_dev}:{st.st_ino}{suffix}"


def entries(fd):
    items = []
    with os.scandir(fd) as it:
        for e in it:
            if len(items) >= 20000:
                raise OverflowError
            try:
                meta = e.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            kind = "blocked"
            if stat.S_ISREG(meta.st_mode):
                kind = "file"
            if stat.S_ISDIR(meta.st_mode):
                kind = "dir"
            try:
                validate(e.name)
            except ValueError:
                kind = "blocked"
            items.append(
                {
                    "name": e.name,
                    "kind": kind,
                    "identity": identity(meta),
                    "size": meta.st_size if kind == "file" else None,
                }
            )
    return sorted(items, key=lambda x: (x["kind"] != "dir", x["name"].casefold()))


def send(obj):
    print(json.dumps(obj), flush=True)


def create(root, action, path, size):
    parent, _, name = path.rpartition("/")
    if not name or type(size) is not int or size < 0:
        raise ValueError
    directory = confined(
        root,
        parent or ".",
        os.O_DIRECTORY | os.O_PATH,
        RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS,
    )
    if action == "mkdir":
        os.mkdir(name, 0o700, dir_fd=directory)
        send({"done": True})
        return
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError
    # O_TMPFILE has no directory entry, even on cancellation or process death.
    with os.fdopen(
        os.open(".", os.O_TMPFILE | os.O_WRONLY, 0o600, dir_fd=directory),
        "wb",
        buffering=0,
    ) as temp:
        received = 0
        send({"received": 0})
        while received < size:
            count = min(262144, size - received)
            data = sys.stdin.buffer.read(count)
            if len(data) != count or temp.write(data) != count:
                raise ValueError
            received += count
            send({"received": received})
        if sys.stdin.buffer.read(1) != b"!":
            return
        os.fsync(temp.fileno())
        # linkat only succeeds if no target exists, including a late conflict.
        os.link(
            "/proc/self/fd/" + str(temp.fileno()),
            name,
            dst_dir_fd=directory,
            follow_symlinks=True,
        )
        send({"done": True})


def version(st, data):
    import hashlib

    identity = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    return hashlib.sha256(str(identity).encode() + data).hexdigest()


def save(root, path, base, text):
    import fcntl
    import secrets

    data = text.encode()
    if len(data) > LIMIT or b"\0" in data or not base:
        raise ValueError
    parent, _, name = path.rpartition("/")
    flags = RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS
    directory = confined(root, parent or ".", os.O_RDONLY | os.O_DIRECTORY, flags)
    # Cooperating Web writes serialize. An unrelated CLI need not take this lock.
    fcntl.flock(directory, fcntl.LOCK_EX)

    def check():
        fd = confined(directory, name, os.O_PATH, flags)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError
        with open("/proc/self/fd/" + str(fd), "rb") as old:
            previous = old.read(LIMIT + 1)
        if version(st, previous) != base:
            raise FileExistsError
        if st.st_uid != os.getuid() or not st.st_mode & 0o200 or st.st_nlink != 1:
            raise PermissionError
        if len(previous) > LIMIT or b"\0" in previous:
            raise ValueError
        previous.decode()
        return st

    st = check()
    with os.fdopen(
        os.open(".", os.O_TMPFILE | os.O_WRONLY, 0o600, dir_fd=directory), "wb"
    ) as temp:
        temp.write(data)
        temp.flush()
        os.fchmod(temp.fileno(), st.st_mode & 0o777)
        os.fsync(temp.fileno())
        tmp = ".rex-save-" + secrets.token_hex(16)
        os.link(
            "/proc/self/fd/" + str(temp.fileno()),
            tmp,
            dst_dir_fd=directory,
            follow_symlinks=True,
        )
        try:
            check()
            os.replace(tmp, name, src_dir_fd=directory, dst_dir_fd=directory)
        except BaseException:
            os.unlink(tmp, dir_fd=directory)
            raise
        os.fsync(directory)
        send(
            {
                "version": version(os.fstat(temp.fileno()), data),
                "identity": identity(os.fstat(temp.fileno())),
            }
        )


class DeleteInterrupted(OSError):
    """A recursive removal started, so earlier entries may already be gone."""


def remove_entry(parent, name, st):
    if not stat.S_ISDIR(st.st_mode):
        # unlink removes a nested symlink itself, never its target.
        os.unlink(name, dir_fd=parent)
        return
    fd = confined(
        parent,
        name,
        os.O_RDONLY | os.O_DIRECTORY,
        RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS | RESOLVE_NO_XDEV,
    )
    try:
        if not os.path.samestat(st, os.fstat(fd)):
            raise OSError(errno.ESTALE, "directory changed")
        with os.scandir(fd) as entries:
            for child in entries:
                remove_entry(fd, child.name, child.stat(follow_symlinks=False))
        if not os.path.samestat(
            st, os.stat(name, dir_fd=parent, follow_symlinks=False)
        ):
            raise OSError(errno.ESTALE, "directory changed")
        os.rmdir(name, dir_fd=parent)
    finally:
        os.close(fd)


def mutate(root, action, path, expected, name):
    absolute = "/" + path
    if not path or HOME == absolute or HOME.startswith(absolute + "/"):
        raise PermissionError
    source_parent, _, source = path.rpartition("/")
    parent = confined(
        root,
        source_parent or ".",
        os.O_DIRECTORY | os.O_PATH,
        RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS,
    )
    st = os.stat(source, dir_fd=parent, follow_symlinks=False)
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
        raise PermissionError
    if identity(st) != expected:
        raise OSError(errno.ESTALE, "entry changed")
    if action == "delete":
        try:
            remove_entry(parent, source, st)
        except OSError as exc:
            if stat.S_ISDIR(st.st_mode):
                raise DeleteInterrupted(
                    exc.errno, "recursive removal interrupted"
                ) from exc
            raise
        send({"done": True, "path": absolute})
        return
    validate(name)
    if not name or "/" in name or len(name.encode()) > 255:
        raise ValueError
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOSYS, "renameat2")
    if rename(parent, source.encode(), parent, name.encode(), 1) != 0:
        raise OSError(ctypes.get_errno(), "RENAME_NOREPLACE")
    send({"done": True, "path": os.path.join("/", source_parent, name)})


def serve(action, path, size=0, base=None, text=None, expected=None, name=None):
    validate(path)
    # Resolve the home on the target, never on the web server for an SSH host.
    if path == "~" or path.startswith("~/"):
        path = path[1:].lstrip("/")
    absolute = os.path.join(HOME, path)
    # A typed directory may use e.g. /var/run. Resolve it once, then reopen
    # the canonical directory without traversing symlinks during mutations.
    if action == "tree":
        absolute = os.path.realpath(absolute, strict=True)
    if absolute.split("/")[1] in ("proc", "sys", "dev"):
        raise PermissionError
    path = absolute.lstrip("/")
    root = os.open("/", os.O_PATH | os.O_DIRECTORY)
    if action in ("rename", "delete"):
        return mutate(root, action, path, expected, name)
    if action == "save":
        try:
            return save(root, path, base, text)
        except (FileNotFoundError, NotADirectoryError):
            raise FileExistsError
    if action in ("mkdir", "upload"):
        return create(root, action, path, size)
    fd = confined(
        root,
        path or ".",
        os.O_PATH,
        RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS,
    )
    st = os.fstat(fd)
    # Reopen the pinned inode only after excluding devices, pipes and sockets.
    pinned = "/proc/self/fd/" + str(fd)
    if action == "tree" and stat.S_ISDIR(st.st_mode):
        send(
            {
                "path": absolute,
                "home": HOME,
                "items": entries(os.open(pinned, os.O_DIRECTORY | os.O_RDONLY)),
            }
        )
        return
    if action == "tree" and stat.S_ISREG(st.st_mode):
        send({"kind": "file", "path": absolute})
        return
    if action not in ("preview", "download") or not stat.S_ISREG(st.st_mode):
        raise PermissionError
    with open(pinned, "rb") as f:
        if action == "preview":
            buf = f.read(LIMIT + 1)
            image = None
            if buf.startswith(b"\x89PNG\r\n\x1a\n"):
                image = "image/png"
            elif buf.startswith(b"\xff\xd8\xff"):
                image = "image/jpeg"
            elif buf.startswith((b"GIF87a", b"GIF89a")):
                image = "image/gif"
            elif buf.startswith(b"RIFF") and buf[8:12] == b"WEBP":
                image = "image/webp"
            text = None
            if not image and b"\0" not in buf:
                import codecs

                try:
                    text = codecs.getincrementaldecoder("utf-8")().decode(
                        buf[:LIMIT], final=len(buf) <= LIMIT
                    )
                except UnicodeDecodeError:
                    pass
            editable = (
                text is not None
                and len(buf) <= LIMIT
                and st.st_uid == os.getuid()
                and st.st_nlink == 1
                and st.st_mode & 0o200
            )
            send(
                {
                    "size": st.st_size,
                    "text": text,
                    "image": image,
                    "truncated": len(buf) > LIMIT,
                    "version": version(st, buf) if editable else None,
                }
            )
            return
        # After the header, stdout must contain only file bytes.
        try:
            send({"size": st.st_size})
            left = st.st_size
            while left:
                start = time.monotonic()
                part = f.read(min(left, 65536))
                if not part:
                    sys.exit(1)
                sys.stdout.buffer.write(part)
                left -= len(part)
                # Pace bulk SSH traffic at the sender to leave room for terminal frames.
                if left and st.st_size >= (1 << 20):
                    time.sleep(
                        max(0, len(part) / (4 << 20) - (time.monotonic() - start))
                    )
        except OSError:
            sys.exit(1)


if __name__ == "__main__":
    try:
        serve(**json.loads(sys.stdin.buffer.readline()))
    except ValueError:
        send({"error": 400})
    except OverflowError:
        send({"error": 413})
    except FileExistsError:
        send({"error": 409})
    except OSError as e:
        code = 507 if e.errno in (errno.ENOSPC, errno.EDQUOT) else 403
        if e.errno in (errno.ENOENT, errno.ENOTDIR):
            code = 404
        if e.errno == errno.ESTALE:
            code = 412
        if e.errno == errno.EXDEV:
            code = 422
        if e.errno in (errno.ENOSYS, errno.EINVAL):
            code = 503
        send({"error": code, "partial": isinstance(e, DeleteInterrupted)})
