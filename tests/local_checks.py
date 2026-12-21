"""Run browser and PTY checks serially without using configured Rex endpoints."""

import asyncio
import shutil
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

from tests.https_live_test import browser_env
from tests.isolated import daemon

# The first group uses Playwright routes, offline registries or its own daemons.
STANDALONE = (
    "terminal_input_e2e",
    "appearance_e2e",
    "file_e2e",
    "password_e2e",
    "tools_e2e",
    "arrange_e2e",
    "isolated",
)
INTEGRATION = (
    "activity_e2e",
    "native_files_probe",
    "https_e2e",
    "display_e2e",
    "image_e2e",
    "motion_e2e",
    "rendering_e2e",
)


async def check(name, root):
    env = browser_env()
    for key in (
        "REX_TEST_SSH",
        "REX_TEST_DOWNLOAD",
        "REX_UI_CAPTURE",
        "PI_MOTION",
        "GHOSTTY_WEB",
        "MATCH_GRID",
    ):
        env.pop(key, None)
    env["REX_WEB_STATE_DIR"] = str(root / "web")
    print(f"\nRunning tests.{name}", flush=True)
    fixture = nullcontext(root / "offline.sock") if name in STANDALONE else daemon(root)
    async with fixture as sock:
        env["REX_TEST_SOCKET"] = str(sock)
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-u", "-m", "tests." + name, env=env
        )
        try:
            status = await proc.wait()
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()
        if status:
            raise SystemExit(f"tests.{name} failed with exit code {status}")


async def main():
    modules = [*STANDALONE, *INTEGRATION]
    if shutil.which("vi") and shutil.which("tmux"):
        modules.append("tui_e2e")
    else:
        print(
            "Skipping optional Vim and tmux checks. Both vi and tmux are required.",
            flush=True,
        )
    with tempfile.TemporaryDirectory(prefix="rex-check-") as tmp:
        for name in modules:
            await check(name, Path(tmp) / name)
    print(f"\n{len(modules)} local browser and protocol checks passed.")


if __name__ == "__main__":
    asyncio.run(main())
