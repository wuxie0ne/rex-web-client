"""Install the pinned hc runtime into this worktree only, without starting it."""

import hashlib
import io
import os
import platform
import subprocess
import tarfile
import tempfile
from pathlib import Path

VERSION = "0.1.23"
DIGESTS = {
    "x86_64": "c2779a183d8dae5183e08a3492b7fcb24e95d5da26386428365a884a9c02066d",
    "aarch64": "7ea2d4a3ed1d5b8b93331f72666aabf6e219dc73c1791a84ab4ff4a6ef93483d",
}


def main():
    arch = platform.machine()
    if platform.system() != "Linux" or arch not in DIGESTS:
        raise SystemExit("Use a supported Linux host, or configure hc_socket.")
    url = f"https://releases.herdr.dev/core/{VERSION}/herdr-core-linux-{arch}.tar.gz"
    data = subprocess.check_output(
        ["curl", "-q", "-fsSL", "--proto", "=https", "--max-time", "90", url]
    )
    if hashlib.sha256(data).hexdigest() != DIGESTS[arch]:
        raise SystemExit("herdr-core archive checksum mismatch")
    root = Path(__file__).resolve().parents[1] / ".venv"
    notices = root / "share/herdr-core"
    notices.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for name in ("LICENSE", "THIRD-PARTY-NOTICES"):
            (notices / name).write_bytes(archive.extractfile(name).read())
        target = root / "bin/ade-hc"
        with tempfile.NamedTemporaryFile(dir=target.parent, delete_on_close=False) as f:
            f.write(archive.extractfile("herdr-core").read())
            f.close()
            os.chmod(f.name, 0o755)
            os.replace(f.name, target)
    print(f"Installed herdr-core {VERSION} in .venv/bin/ade-hc")


if __name__ == "__main__":
    main()
