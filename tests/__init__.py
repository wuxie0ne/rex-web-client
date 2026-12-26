"""Expose the frozen Python gateway only in the test process."""

import sys
from pathlib import Path

# Its original absolute imports must also win over the upgrade launcher.
sys.path.insert(0, str(Path(__file__).resolve().parent / "reference"))
