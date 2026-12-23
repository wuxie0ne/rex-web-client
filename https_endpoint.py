"""Server-configured HTTPS origins for both host transports."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class HttpsEndpoint:
    """Concrete HTTPS origin. The machine registry enforces server authorization."""

    origin: str

    def __post_init__(self):
        match = re.fullmatch(
            r"https://([a-z0-9.-]{1,253})(?::([1-9][0-9]{0,4}))?", self.origin
        )
        if not match:
            raise ValueError("expected a lowercase HTTPS origin without a path")
        domain, port = match.groups()
        labels = domain.split(".")
        if (
            len(labels) < 2
            or not labels[-1].isalpha()
            or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                for part in labels
            )
            or (port and int(port) > 65535)
        ):
            raise ValueError("invalid HTTPS host or port")


async def reject_redirect(session, context, params):
    raise ConnectionError("Upstream redirects are not allowed")
