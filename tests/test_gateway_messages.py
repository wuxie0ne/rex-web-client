"""Keep public gateway error codes in sync with the browser catalog."""

import re
import unittest
from pathlib import Path


class GatewayMessages(unittest.TestCase):
    def test_gateway_errors(self):
        catalog = Path("frontend/i18n/messages.ts").read_text()
        codes = set(re.findall(r'"(portico\.\w+)":', catalog))
        sent = set()
        for module in Path("server/internal/web").rglob("*.go"):
            if not module.name.endswith("_test.go"):
                sent.update(re.findall(r'"(portico\.\w+)"', module.read_text()))
        self.assertEqual(codes, sent)
