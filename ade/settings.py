"""Shared host settings. Credentials stay on the server."""

import os
import re
from pathlib import Path


def default_dir():
    return Path.home() / ".local/state/rex-web-ade/host"


def read_token(path):
    if not path:
        return None
    file = Path(path).expanduser()
    if (
        not file.is_file()
        or file.stat().st_uid != os.getuid()
        or file.stat().st_mode & 0o077
    ):
        raise ValueError("Use a private ADE token file (0600)")
    token = file.read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", token):
        raise ValueError("Expected a URL-safe ADE token (32–256 characters)")
    return "Bearer " + token
