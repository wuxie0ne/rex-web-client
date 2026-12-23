"""Run on the execution machine to start ADE and print a one-use invitation."""

import argparse
import asyncio
import os
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

from . import tailnet
from .endpoint import Endpoint, HostError
from .host import settings
from .pairing import LIFETIME, origin

SERVICE = "rex-web-ade-host.service"
ROOT = Path(__file__).resolve().parents[1]


def serve_needed(config, url, target):
    """Never take over an existing HTTPS listener or a public Funnel."""
    authority = urlsplit(url).netloc
    port = str(tailnet.PORT)
    conflict = f"Port {port} already has a Serve or Funnel configuration. Use a separate private HTTPS proxy and --url."
    for child in (config.get("Foreground") or {}).values():
        if not serve_needed(child, url, target):
            raise RuntimeError(conflict)
    tcp = config.get("TCP") or {}
    web = config.get("Web") or {}
    if any(
        k.endswith(":" + port) and allowed
        for k, allowed in (config.get("AllowFunnel") or {}).items()
    ):
        raise RuntimeError(conflict)
    if port not in tcp and not any(k.endswith(":" + port) for k in web):
        return True
    if tcp.get(port, {}).get("HTTPS") is True and web.get(authority, {}).get(
        "Handlers"
    ) == {"/": {"Proxy": target}}:
        return False
    raise RuntimeError(conflict)


def service_unit(root):
    if not str(root).isprintable() or str(root) != str(root).strip():
        raise RuntimeError("Use a checkout with a printable path.")
    return f"""[Unit]
Description=ADE execution host

[Service]
WorkingDirectory={str(root).replace("%", "%%")}
ExecStart=/usr/bin/env .venv/bin/python -m ade.host --remote
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""


def listening(path):
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(2)
        try:
            probe.connect(str(path))
            return True
        except (FileNotFoundError, ConnectionRefusedError):
            return False


def ensure_service(state):
    if listening(state / "remote.sock"):
        return
    if listening(state / "host.sock"):
        raise RuntimeError(
            "An ADE host already uses this state. Start it with --remote during a planned restart."
        )
    unit = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "systemd/user"
        / SERVICE
    )
    expected = service_unit(ROOT)
    if unit.exists():
        if unit.read_text() != expected:
            raise RuntimeError(f"Existing {SERVICE} differs. Check your user service.")
    else:
        loaded = subprocess.check_output(
            ["systemctl", "--user", "show", SERVICE, "--property=LoadState", "--value"],
            text=True,
        ).strip()
        if loaded != "not-found":
            raise RuntimeError(f"Another {SERVICE} is already installed.")
        unit.parent.mkdir(exist_ok=True, parents=True)
        with unit.open("x") as out:
            out.write(expected)
    print(f"Starting {SERVICE} for this account.", flush=True)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", SERVICE], check=True)
    deadline = time.monotonic() + 25
    while not listening(state / "remote.sock"):
        if time.monotonic() > deadline:
            raise RuntimeError(f"Check systemctl --user status {SERVICE}.")
        time.sleep(0.15)
    linger = subprocess.run(
        ["loginctl", "show-user", str(os.getuid()), "--property=Linger", "--value"],
        check=False,
        capture_output=True,
        text=True,
    )
    if linger.stdout.strip() != "yes":
        print(
            "To keep the user service running after logout, check loginctl enable-linger."
        )


async def check_listener(state):
    # The local socket may allow passwordless access. Check the actual target
    # before asking Serve to make it reachable by any other machine.
    endpoint = Endpoint.from_config({"socket": str(state / "remote.sock")})
    async with (
        endpoint.connection() as client,
        client.get("/v1/terminals", allow_redirects=False) as response,
    ):
        if response.status != 401:
            raise RuntimeError("Remote listener did not reject anonymous access.")


async def admin(cfg, state, action):
    endpoint = Endpoint.from_config(
        {
            "socket": str(state / "host.sock"),
            "token_file": cfg.get("token_file"),
        }
    )
    async with asyncio.timeout(12):
        return await endpoint.request("pair/admin", action)


def run(args):
    if os.getuid() == 0:
        raise RuntimeError("Run as your regular execution account.")
    cfg, state = settings()
    if args.revoke:
        asyncio.run(admin(cfg, state, {"revoke": True}))
        print("Revoked all paired gateways and cancelled the current code.")
        return
    target = "unix:" + str(state / "remote.sock")
    if args.url:
        url = origin(args.url)
        setup = False
    else:
        info = tailnet.status()
        url = tailnet.address(info["Self"])
        if urlsplit(url).hostname not in (info.get("CertDomains") or []):
            raise RuntimeError("Enable HTTPS certificates for this tailnet first.")
        setup = serve_needed(tailnet.status("serve"), url, target)
    ensure_service(state)
    asyncio.run(check_listener(state))
    if setup:
        print(f"Enabling private Tailscale Serve on port {tailnet.PORT}.", flush=True)
        subprocess.run(
            ["sudo", "tailscale", "serve", "--bg", f"--https={tailnet.PORT}", target],
            check=True,
        )
    # Issue via the private socket only. Never put a code in argv or the journal.
    data = asyncio.run(admin(cfg, state, {"origin": url}))
    print(
        f"Paste this line in Settings → Hosts → Add ADE host within {LIFETIME // 60} minutes."
    )
    print(url, data["code"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument(
        "--url", help="Use your existing private HTTPS proxy to remote.sock"
    )
    options.add_argument(
        "--revoke", action="store_true", help="Revoke all paired gateways"
    )
    try:
        run(parser.parse_args())
    except HostError as exc:
        if exc.error == "gateway_limit":
            raise SystemExit(
                "Gateway limit reached. Remove unused connections first."
            ) from None
        raise SystemExit("Check the running host and its --remote option.") from None
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, aiohttp.ClientError, subprocess.SubprocessError, KeyError):
        raise SystemExit(
            "Could not prepare remote access. Check the ADE host, user service and HTTPS proxy."
        ) from None


if __name__ == "__main__":
    main()
