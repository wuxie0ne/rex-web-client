"""Disposable Git repositories without personal configuration."""

import os
import subprocess


def git(root, *args):
    return (
        subprocess.check_output(
            ["git", "-C", root, *args],
            env={
                **os.environ,
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_SYSTEM": os.devnull,
            },
        )
        .decode()
        .strip()
    )


def repository(root):
    root.mkdir()
    git(root, "init", "-q", "--template=", "-b", "main")
    (root / ".git/info").mkdir(exist_ok=True)
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.com")
    (root / "app.py").write_text("value = 1\n")
    git(root, "add", "app.py")
    git(root, "commit", "-qm", "Sample")
    (root / "app.py").write_text("value = 2\n")
