"""Fail (exit 1) when a report falls below the minimums in thresholds.json.

    python -m cyberai_eval.gate reports/ci.json thresholds.json

thresholds.json maps ``system -> "task.metric.path" -> minimum``. Raise the
minimums when a feature improves a metric so regressions are caught.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def lookup(data: dict, dotted: str):
    for part in dotted.split("."):
        data = data[part]
    return data


def check(report: dict, thresholds: dict) -> list[str]:
    failures = []
    for system, metrics in thresholds.items():
        if system.startswith("_"):
            continue
        result = report["systems"].get(system)
        if result is None:
            failures.append(f"{system}: missing from report")
            continue
        for path, minimum in metrics.items():
            value = lookup(result, path)
            status = "ok " if value >= minimum else "FAIL"
            print(f"[{status}] {system} {path} = {value:.4f} (min {minimum})")
            if value < minimum:
                failures.append(f"{system} {path}: {value:.4f} < {minimum}")
    return failures


def main() -> None:
    report = json.loads(Path(sys.argv[1]).read_text())
    thresholds = json.loads(Path(sys.argv[2]).read_text())
    failures = check(report, thresholds)
    print(f"{len(failures)} gate failure(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
