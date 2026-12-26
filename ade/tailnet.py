"""The zero-configuration path trusts exact Tailscale peer names on one port."""

import json
import subprocess

from .pairing import origin

PORT = 8443


def status(*args):
    try:
        result = subprocess.run(
            ["tailscale", *args, "status", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=True,
        )
        data = json.loads(result.stdout)
        if isinstance(data, dict) and (args or data.get("BackendState") == "Running"):
            return data
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    raise RuntimeError("Check that Tailscale is installed, running and signed in.")


def address(node):
    name = node["DNSName"].rstrip(".").lower()
    if not name.endswith(".ts.net"):
        raise ValueError("Expected a Tailscale HTTPS name")
    return origin(f"https://{name}:{PORT}")


def is_peer(url):
    # Never return the peer list or its private metadata to the browser.
    for peer in (status().get("Peer") or {}).values():
        try:
            if url == address(peer):
                return True
        except (KeyError, ValueError, AttributeError):
            continue
    return False


def resolve(name):
    """Expand a short name from the peer set without exposing the inventory."""
    matches = []
    for peer in (status().get("Peer") or {}).values():
        try:
            url = address(peer)
        except (KeyError, ValueError, AttributeError):
            continue
        if name == url.split("//")[1].split(".")[0]:
            matches.append(url)
    if len(matches) != 1:
        raise ValueError("expected exactly one known Tailscale machine")
    return matches[0]
