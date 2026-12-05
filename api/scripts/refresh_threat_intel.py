"""Download the CISA KEV catalogue and FIRST EPSS scores into DATA_DIR/threat-intel (run daily)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.risk import vulns  # noqa: E402

if __name__ == "__main__":
    print(json.dumps(vulns.refresh(), indent=2))
