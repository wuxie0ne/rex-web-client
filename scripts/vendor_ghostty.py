"""Rebuild the pinned Ghostty browser dependencies. Run after mise run setup."""

import hashlib
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path

REVISION = "d38d376527b766581c06144abb3a262e23bb1bf1"
ARCHIVE = "1fb7f782fc0fdfaa9a3f3ba0ca6307f1ecacfe3e4c1d5de6741ce51b40ac773b"


def download(path, url, expected):
    subprocess.run(["curl", "-fsSL", "--max-time", "90", url, "-o", path], check=True)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")


def rebuild(tmp):
    source = tmp / "ghostty-web.tar.gz"
    download(
        source,
        f"https://codeload.github.com/coder/ghostty-web/tar.gz/{REVISION}",
        ARCHIVE,
    )
    with tarfile.open(source) as archive:
        archive.extractall(tmp, filter="data")
    root = tmp / f"ghostty-web-{REVISION}"
    manifest = json.loads((root / "ghostty-build.json").read_text())
    version = manifest["version"]
    wasm = tmp / "ghostty.wasm"
    download(
        wasm,
        f"https://release.files.ghostty.org/libghostty-vt/{version}/ghostty-vt-{version}-small.wasm",
        manifest["wasmSha256"],
    )
    # Use the upstream sources unchanged. The browser adapter passes an
    # instance directly, so the optional Node filesystem loader is unused.
    bundle = subprocess.check_output(
        [
            "node_modules/.bin/esbuild",
            root / "lib/index.ts",
            "--bundle",
            "--platform=browser",
            "--target=es2022",
            "--format=esm",
            "--minify",
            "--external:fs/promises",
            f"--banner:js=// coder/ghostty-web {REVISION} (MIT, see ghostty-web.LICENSE)",
        ]
    )
    Path("static/ghostty-web.js").write_bytes(bundle)
    Path("static/ghostty-web.LICENSE").write_bytes((root / "LICENSE").read_bytes())
    Path("static/ghostty.wasm").write_bytes(wasm.read_bytes())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        rebuild(Path(temp))
