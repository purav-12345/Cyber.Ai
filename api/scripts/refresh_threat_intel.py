"""Refresh the public threat feeds in DATA_DIR/threat-intel (run daily, e.g. from cron).

* CISA KEV catalogue and FIRST EPSS scores (feature 8)
* NVD CVEs modified in the last ``--nvd-days`` days, with CPE data, and the NVD
  records of KEV entries added since ``--kev-since`` (feature 13)
* vendor advisory feeds (``INTEL_ADVISORY_FEEDS``, feature 13)

Without an NVD API key (``NVD_API_KEY``), NVD allows 5 requests per 30 seconds,
so the first KEV backfill takes a while; later runs only fetch what is new.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.services import intel  # noqa: E402
from app.services.risk import vulns  # noqa: E402

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--nvd-days", type=int, default=7)
    p.add_argument("--kev-since", default="2024-01-01")
    p.add_argument("--kev-limit", type=int, default=200)
    p.add_argument("--skip-advisories", action="store_true")
    a = p.parse_args()
    settings = get_settings()
    report = vulns.refresh()
    report["nvd_cves"] = intel.refresh_nvd(days=a.nvd_days, api_key=settings.nvd_api_key)
    report["kev_backfilled"] = intel.backfill_kev(a.kev_since, a.kev_limit, api_key=settings.nvd_api_key)
    if not a.skip_advisories:
        report["advisories"] = intel.refresh_advisories(list(settings.intel_advisory_feeds))
    print(json.dumps(report | intel.feed_status(), indent=2))
