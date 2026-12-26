"""Exercise only temporary aliases and sockets. Never read user SSH settings."""

import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

CONNECTOR = Path(__file__).resolve().parents[1] / "scripts/portico-ssh"


class Connector(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.env = {
            "HOME": str(self.root),
            "XDG_RUNTIME_DIR": str(self.root),
            "PATH": f"{self.root}:/usr/bin:/bin",
        }
        self.directory = self.root / "portico-ssh-build"
        self.sock = self.directory / "host.sock"
        self.ssh = self.root / "ssh"
        self.ssh.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        self.ssh.chmod(0o700)

    def invoke(self, *args):
        return subprocess.run(
            [CONNECTOR, *args],
            check=False,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=3,
        )

    def test_arguments(self):
        remote = "/run/private directory/host.sock"
        result = self.invoke("build", remote)
        self.assertEqual(result.returncode, 0, result.stderr)
        args = result.stdout.splitlines()
        self.assertEqual(args[-3:], ["-L", f"{self.sock}:{remote}", "build"])
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("BatchMode=yes", args)
        self.assertIn("ExitOnForwardFailure=yes", args)
        self.assertIn("StreamLocalBindUnlink=no", args)

    def test_invalid_input(self):
        for args in [
            (),
            ("-V", "/tmp/test"),
            ("../other", "/tmp/test"),
            ("build", "relative"),
            ("build", "/a:22"),
            ("build", "/" + "x" * 107),
        ]:
            with self.subTest(args=args):
                self.assertEqual(self.invoke(*args).returncode, 64)
        self.assertFalse(self.directory.exists())

    def test_unsafe_directory(self):
        self.directory.symlink_to(self.root)
        self.assertEqual(self.invoke("build", "/run/host.sock").returncode, 64)
        self.directory.unlink()
        self.directory.mkdir()
        self.directory.chmod(0o755)
        self.assertEqual(self.invoke("build", "/run/host.sock").returncode, 64)

    def test_existing_listener(self):
        self.directory.mkdir(mode=0o700)
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(self.sock))
            listener.listen()
            before = self.sock.stat()
            result = self.invoke("build", "/run/host.sock")
            self.assertEqual(result.returncode, 73)
            self.assertTrue(os.path.samestat(before, self.sock.stat()))
