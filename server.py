"""Compatibility entry point for checkout services predating the Go gateway."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    binary = Path(__file__).resolve().parent / "dist/portico"
    if not binary.is_file():
        sys.exit(
            "Build the Go gateway with 'mise run web-build' before starting Portico."
        )
    os.execv(
        binary,
        [str(binary), "serve", *(arg for arg in sys.argv[1:] if arg != "--service")],
    )
