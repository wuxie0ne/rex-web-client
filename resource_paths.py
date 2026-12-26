"""Path and revision syntax shared by browser resources and task records."""

import re

COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def validate_path(path):
    """Check browser paths and task references without accessing gateway disk."""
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
