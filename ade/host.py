"""Independent, single-user ADE host. Listens only on private Unix sockets."""

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path
from weakref import WeakSet

from aiohttp import web

from ade.pairing import Pairing
from ade.responses import compress_json
from ade.settings import child_environment, default_dir, read_token


def make_host(state, hc_socket, profiles, token=None, *, remote=False, git_bin="git"):
    import files
    import git_review
    from ade import agents, disk, review_checks, terminals
    from ade.hc import HcError

    pairing = Pairing(state) if remote else None

    @web.middleware
    async def authorize(request, handler):
        # A gateway configured for bearer authentication must not silently
        # succeed against a host started without its token configuration.
        authorization = request.headers.get("Authorization")
        if pairing and not pairing.local_request(request):
            pairing.authorize(request)
        elif not secrets.compare_digest(
            (authorization or "").encode(), (token or "").encode()
        ):
            raise web.HTTPUnauthorized()
        try:
            with git_review.GIT_BINARY.set(git_bin):
                response = await handler(request)
                if request.method in ("GET", "HEAD") and not response.prepared:
                    files.require_authorized(request)
                    compress_json(request, response)
                return response
        except web.HTTPException as exc:
            headers = {
                k: v for k, v in exc.headers.items() if k.lower() == "x-delete-state"
            }
            return web.json_response(
                {"error": exc.reason}, status=exc.status, headers=headers
            )
        except HcError as exc:
            return web.json_response({"error": exc.kind}, status=409)
        except OSError:
            return web.json_response({"error": "unavailable"}, status=503)

    app = web.Application(middlewares=[authorize], client_max_size=128 << 10)
    if pairing:
        pairing.install(app)
    disk.install(app)
    sessions = terminals.install(app, hc_socket, state)
    conversations = agents.install(app, profiles, state)
    review_checks.install(app, conversations, sessions)
    # The terminal hubs shut down their writers first. Idle event feeds and
    # incomplete file transfers must also wake immediately when the host stops.
    streams = WeakSet()

    async def track(request, response):
        if isinstance(response, web.WebSocketResponse):
            streams.add(response)

    async def close_streams(app):
        await asyncio.gather(*(ws.close(code=1001) for ws in streams if not ws.closed))

    app.on_response_prepare.append(track)
    app.on_shutdown.append(close_streams)
    return app


def start_hc(state, binary):
    """Use a separate hc session, never the user's default or inherited session."""
    path = state / "hc.sock"
    binary = Path(binary).expanduser()
    if not binary.is_file():
        raise SystemExit("Install the private runtime with mise run ade-setup")
    env = {k: v for k, v in child_environment().items() if not k.startswith("HC_")}
    key = hashlib.sha256(os.fsencode(state)).hexdigest()[:16]
    env.update(HC_SESSION="ade-" + key, HC_SOCKET=str(path))
    subprocess.run(
        [binary.resolve(), "server", "start"],
        check=True,
        env=env,
        cwd=Path.home(),
        timeout=20,
        stdout=subprocess.DEVNULL,
    )
    return path


def bind_socket(path):
    # aiohttp's UnixSite removes an existing socket, including a live one.
    sock = socket.socket(socket.AF_UNIX)
    try:
        if path.is_socket():
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(1)
                try:
                    probe.connect(str(path))
                except ConnectionRefusedError:
                    path.unlink()
                else:
                    raise SystemExit("An ADE host is already running")
        sock.bind(str(path))
        path.chmod(0o600)
        sock.listen()
        return sock
    except BaseException:
        sock.close()
        raise


def settings(config=None):
    path = config or Path("ade-host.json")
    cfg = json.loads(path.read_text()) if config or path.exists() else {}
    if cfg.keys() - {
        "agent_profiles",
        "git_bin",
        "state_dir",
        "hc_socket",
        "hc_bin",
        "token_file",
    }:
        raise SystemExit("Unrecognized ADE host configuration key")
    if "git_bin" in cfg:
        binary = cfg["git_bin"]
        if not (
            isinstance(binary, str)
            and os.path.isabs(binary)
            and os.path.isfile(binary)
            and os.access(binary, os.X_OK)
        ):
            raise SystemExit("Set git_bin to an absolute path to an executable Git")
    state = Path(cfg.get("state_dir", default_dir())).expanduser().resolve()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
        raise SystemExit("Use a private ADE host directory (0700)")
    return cfg, state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument(
        "--remote",
        action="store_true",
        help="Also serve paired gateways on remote.sock",
    )
    args = parser.parse_args()
    cfg, state = settings(args.config)
    token = read_token(cfg.get("token_file"))
    with ExitStack() as stack:
        sockets = []
        for name in ["host.sock", "remote.sock"] if args.remote else ["host.sock"]:
            path = state / name
            sockets.append(stack.enter_context(bind_socket(path)))
            stack.callback(path.unlink, missing_ok=True)
        if "hc_socket" in cfg:
            hc_socket = Path(cfg["hc_socket"]).expanduser().resolve()
        else:
            binary = Path(__file__).resolve().parents[1] / ".venv/bin/ade-hc"
            hc_socket = start_hc(state, cfg.get("hc_bin", binary))
        app = make_host(
            state,
            hc_socket,
            cfg.get("agent_profiles", {}),
            token,
            remote=args.remote,
            git_bin=cfg.get("git_bin", "git"),
        )
        web.run_app(app, sock=sockets, access_log=None, shutdown_timeout=4)


if __name__ == "__main__":
    main()
