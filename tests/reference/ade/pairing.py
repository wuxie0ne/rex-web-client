"""Pair a gateway with the remote listener of a single execution host."""

from https_endpoint import HttpsEndpoint

ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def origin(value):
    if not isinstance(value, str):
        raise TypeError("Expected an HTTPS address")
    return HttpsEndpoint(value.strip().removesuffix("/")).origin.removesuffix(":443")


def normalize_code(value):
    if isinstance(value, str):
        compact = value.strip().upper().replace("-", "").replace(" ", "")
        if len(compact) == 16 and all(c in ALPHABET for c in compact):
            return compact
    raise ValueError("Invalid pairing code")
