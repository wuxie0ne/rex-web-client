"""Synchronous JSON replacement for private gateway state."""

import json
import os
from tempfile import NamedTemporaryFile


def write_json(path, data):
    """Replace a private state file in an existing directory."""
    with NamedTemporaryFile(dir=path.parent, mode="w", delete_on_close=False) as f:
        json.dump(data, f)
        f.close()
        os.replace(f.name, path)
