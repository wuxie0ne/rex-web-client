"""Produce Linux executables using architecture-specific verified core archives."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from install_hc import DIGESTS, VERSION

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
SERVER = ROOT / "server"


def build(cpu, version):
    arch = {"arm64": "aarch64", "amd64": "x86_64"}[cpu]
    url = f"https://releases.herdr.dev/core/{VERSION}/herdr-core-linux-{arch}.tar.gz"
    archive = DIST / f"hc-{VERSION}-{arch}.tar.gz"
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        staging = Path(tmp)
        if not archive.exists():
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "-fsSL",
                    "--proto",
                    "=https",
                    "--retry",
                    "2",
                    "--max-time",
                    "90",
                    "-o",
                    staging / "core",
                    url,
                ],
                check=True,
            )
            (staging / "core").replace(archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != DIGESTS[arch]:
            raise SystemExit(
                "Invalid core archive. Remove the cached archive and retry."
            )
        overlay = staging / "overlay.json"
        overlay.write_text(
            json.dumps(
                {
                    "Replace": {
                        str(SERVER / "internal/bundle/core.payload"): str(archive)
                    }
                }
            )
        )
        name = f"ade-server-linux-{cpu}"
        binary = staging / name
        subprocess.run(
            [
                "go",
                "build",
                "-buildvcs=false",
                "-trimpath",
                f"-overlay={overlay}",
                "-ldflags",
                f"-s -w -X ade/server/internal/host.Version={version}",
                "-o",
                binary,
                "./cmd/ade-server",
            ],
            cwd=SERVER,
            env={**os.environ, "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": cpu},
            check=True,
        )
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        binary.replace(DIST / name)
        (DIST / (name + ".sha256")).write_text(f"{digest}  {name}\n")
        print(name, version, (DIST / name).stat().st_size, "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=["amd64", "arm64"])
    args = parser.parse_args()
    DIST.mkdir(exist_ok=True)
    version = subprocess.check_output(
        ["git", "describe", "--always", "--dirty"], cwd=ROOT, text=True
    ).strip()
    for target in [args.arch] if args.arch else ["arm64", "amd64"]:
        build(target, version)
