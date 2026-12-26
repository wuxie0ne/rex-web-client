"""The zero-configuration path trusts exact Tailscale peer names on one port."""

import asyncio
import json
import socket
import subprocess
from ipaddress import ip_address, ip_network

from aiohttp.resolver import ThreadedResolver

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


_TAILNET_V4 = ip_network("100.64.0.0/10")
_TAILNET_V6 = ip_network("fd7a:115c:a1e0::/48")


class PeerResolver(ThreadedResolver):
    """Keep the HTTPS hostname for TLS, even when the hub opts out of MagicDNS."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        try:
            return await super().resolve(host, port, family)
        except socket.gaierror as error:
            if not host.endswith(".ts.net"):
                raise
            try:
                peers = (await asyncio.to_thread(status)).get("Peer") or {}
                matches = [
                    node
                    for node in peers.values()
                    if node.get("DNSName", "").rstrip(".").lower() == host
                ]
                if len(matches) != 1:
                    raise
                addresses = [
                    ip_address(value)
                    for value in matches[0].get("TailscaleIPs", [])
                    if isinstance(value, str)
                ]
            except (RuntimeError, AttributeError, ValueError, TypeError):
                raise error from None
            results = []
            for ip in addresses:
                if ip not in _TAILNET_V4 and ip not in _TAILNET_V6:
                    continue
                kind = socket.AF_INET if ip.version == 4 else socket.AF_INET6
                if family in (socket.AF_UNSPEC, kind):
                    results.append(
                        {
                            "hostname": host,
                            "host": str(ip),
                            "port": port,
                            "family": kind,
                            "proto": socket.IPPROTO_TCP,
                            "flags": socket.AI_NUMERICHOST | socket.AI_NUMERICSERV,
                        }
                    )
            if not results:
                raise
            return results
