"""Bundle the current host sources without gateway state, secrets or build artifacts."""

import gzip
import io
import json
import os
import tarfile
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# An allowlist also works for a development checkout with uncommitted changes.
FILES = (
    "LICENSE",
    "requirements-host.txt",
    "scripts/install_hc.py",
    "attachments.py",
    "file_worker.py",
    "files.py",
    "git_review.py",
    "https_endpoint.py",
    "state_file.py",
    "worktrees.py",
    "ade/__init__.py",
    "ade/acp.py",
    "ade/acp_delegate.py",
    "ade/acp_history.py",
    "ade/acp_recovery.py",
    "ade/agents.py",
    "ade/disk.py",
    "ade/endpoint.py",
    "ade/hc.py",
    "ade/hc_images.py",
    "ade/host.py",
    "ade/pairing.py",
    "ade/remote.py",
    "ade/responses.py",
    "ade/review_checks.py",
    "ade/settings.py",
    "ade/stream.py",
    "ade/tailnet.py",
    "ade/terminals.py",
)


def host_tasks():
    config = tomllib.loads((ROOT / "mise.toml").read_text())
    lines = ["[tools]"]
    for tool in ("python", "uv"):
        lines.append(f"{tool} = {json.dumps(config['tools'][tool])}")
    lines += ["", "[env]", '_.python.venv = { path = ".venv", create = false }']
    for name in ("ade-setup", "ade-host", "ade-remote"):
        lines += ["", f"[tasks.{name}]"]
        for key in ("description", "run"):
            lines.append(f"{key} = {json.dumps(config['tasks'][name][key])}")
    return ("\n".join(lines) + "\n").encode()


def package(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete_on_close=False) as f:
        with (
            gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as compressed,
            tarfile.open(mode="w", fileobj=compressed) as bundle,
        ):
            for name in (*FILES, "mise.toml"):
                data = (
                    host_tasks() if name == "mise.toml" else (ROOT / name).read_bytes()
                )
                info = tarfile.TarInfo("ade-host/" + name)
                info.size = len(data)
                bundle.addfile(info, io.BytesIO(data))
        f.close()
        os.replace(f.name, target)


if __name__ == "__main__":
    package(ROOT / "dist/ade-host.tar.gz")
    print("Created dist/ade-host.tar.gz for Linux x86-64 and ARM64.")
