"""Shared host settings. Credentials stay on the server."""

import os
import re
from pathlib import Path


def default_dir():
    return Path.home() / ".local/state/rex-web-ade/host"


def child_environment():
    """Keep a project's shells and agent tools out of this service's venv."""
    env = os.environ.copy()
    venv = Path(__file__).resolve().parents[1] / ".venv"
    if env.get("VIRTUAL_ENV") and Path(env["VIRTUAL_ENV"]).resolve() == venv:
        del env["VIRTUAL_ENV"]
        if "PATH" in env:
            env["PATH"] = os.pathsep.join(
                item
                for item in env["PATH"].split(os.pathsep)
                if Path(item).resolve() != venv / "bin"
            )
    return env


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
