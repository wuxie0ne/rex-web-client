"""Synchronous JSON replacement shared by the gateway and execution host."""

import json
import os
from tempfile import NamedTemporaryFile


def write_json(path, data, *, backup=None):
    """Replace a private state file in an existing directory, preserving the first backup."""
    with NamedTemporaryFile(dir=path.parent, mode="w", delete_on_close=False) as f:
        json.dump(data, f)
        f.close()
        # Keep migration backups tied to the original inode. Only create one
        # after the replacement is ready, and never overwrite an earlier one.
        if backup is not None:
            try:
                os.link(path, backup)
            except FileExistsError:
                pass
        os.replace(f.name, path)
