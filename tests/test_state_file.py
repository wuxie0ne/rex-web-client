import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from state_file import write_json


class StateFile(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "state.json"
        self.backup = self.root / "original.json"
        self.path.write_text('{"revision": 0}')

    def test_private_replacement_keeps_original_backup(self):
        original = self.path.stat().st_ino
        for revision in (1, 2):
            data = {"revision": revision, "label": "终端"}
            write_json(self.path, data, backup=self.backup)
            self.assertEqual(self.path.read_text(), json.dumps(data))
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.backup.stat().st_ino, original)
            self.assertEqual(self.backup.read_text(), '{"revision": 0}')
        self.assertCountEqual(self.root.iterdir(), [self.path, self.backup])

    def test_failure_cleans_up_before_backup_or_replacement(self):
        with self.assertRaises(TypeError):
            write_json(self.path, ["partial", object()], backup=self.backup)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        with (
            patch("state_file.os.link", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            write_json(self.path, [], backup=self.backup)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        with (
            patch("state_file.os.replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            write_json(self.path, [], backup=self.backup)
        self.assertCountEqual(self.root.iterdir(), [self.path, self.backup])
        self.assertTrue(self.backup.samefile(self.path))
        self.assertEqual(self.path.read_text(), '{"revision": 0}')
