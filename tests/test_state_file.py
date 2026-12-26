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
        self.path.write_text('{"revision": 0}')

    def test_private_replacement(self):
        for revision in (1, 2):
            data = {"revision": revision, "label": "终端"}
            write_json(self.path, data)
            self.assertEqual(self.path.read_text(), json.dumps(data))
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertCountEqual(self.root.iterdir(), [self.path])

    def test_failure_cleans_up_and_keeps_previous_revision(self):
        with self.assertRaises(TypeError):
            write_json(self.path, ["partial", object()])
        self.assertEqual(list(self.root.iterdir()), [self.path])
        with (
            patch("state_file.os.replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            write_json(self.path, [])
        self.assertCountEqual(self.root.iterdir(), [self.path])
        self.assertEqual(self.path.read_text(), '{"revision": 0}')
