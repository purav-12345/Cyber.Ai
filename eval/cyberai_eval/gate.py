"""Fail (exit 1) when a report falls below the minimums in thresholds.json.

    python -m cyberai_eval.gate reports/ci.json thresholds.json
    python -m cyberai_eval.gate reports/graders.json reports/search.json thresholds-models.json

thresholds.json maps ``system -> "task.metric.path" -> minimum``, or to
``{"max": value}`` for metrics where lower is better (e.g. false-evidence rate).
Tighten the bounds when a feature improves a metric so regressions are caught.
Several reports (from separate runs) are checked as one: their systems are merged.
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
        for path, bound in metrics.items():
            try:
                value = lookup(result, path)
            except (KeyError, TypeError):
                print(f"[FAIL] {system} {path} missing from the report")
                failures.append(f"{system} {path}: missing")
                continue
            if isinstance(bound, dict):
                ok, rule = value <= bound["max"], f"max {bound['max']}"
            else:
                ok, rule = value >= bound, f"min {bound}"
            print(f"[{'ok ' if ok else 'FAIL'}] {system} {path} = {value:.4f} ({rule})")
            if not ok:
                failures.append(f"{system} {path}: {value:.4f} violates {rule}")
    return failures


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit("usage: python -m cyberai_eval.gate REPORT [REPORT ...] THRESHOLDS")
    report: dict = {"systems": {}}
    for path in sys.argv[1:-1]:
        report["systems"].update(json.loads(Path(path).read_text())["systems"])
    thresholds = json.loads(Path(sys.argv[-1]).read_text())
    failures = check(report, thresholds)
    print(f"{len(failures)} gate failure(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
