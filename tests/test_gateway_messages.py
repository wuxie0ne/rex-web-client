"""Keep public gateway error codes in sync with the browser catalog."""

import re
import unittest
from pathlib import Path


class GatewayMessages(unittest.TestCase):
    def test_gateway_errors(self):
        catalog = Path("static/i18n.js").read_text()
        codes = set(re.findall(r'"(portico\.\w+)":', catalog))
        sent = set()
        for module in (
            "machines",
            "tasks",
            "task_checks",
            "session_ops",
            "ade/link",
            "ade/selection",
        ):
            for text in re.findall(r'text="([^"]*)"', Path(module + ".py").read_text()):
                self.assertRegex(text, r"^portico\.\w+$", module)
                sent.add(text)
        self.assertEqual(codes, sent)
