"""Coverage metrics for the control library and an expert review sheet for its mappings.

python scripts/library_report.py            # prints metrics, writes app/data/mapping_review.csv
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services import controls  # noqa: E402


def metrics() -> dict:
    lib = controls.library()["controls"]
    per_control = [sum(len(v) for v in c["mappings"].values()) for c in lib]
    frameworks = {f["id"]: f for f in controls.framework_summaries()}
    covered_total = sum(f["covered_requirements"] for f in frameworks.values())
    multi = sum(1 for c in lib if sum(1 for v in c["mappings"].values() if v) >= 3)
    return {
        "controls": len(lib),
        "frameworks": len(frameworks),
        "requirements_total": sum(f["requirements"] for f in frameworks.values()),
        "requirements_covered": covered_total,
        "coverage": {
            k: {"covered": f["covered_requirements"], "total": f["requirements"], "share": f["coverage"]}
            for k, f in frameworks.items()
        },
        "mean_requirements_per_control": round(sum(per_control) / len(per_control), 2),
        "min_requirements_per_control": min(per_control),
        "max_requirements_per_control": max(per_control),
        "controls_mapping_to_3_or_more_frameworks": multi,
        "questions_saved": {
            "one_question_per_requirement": covered_total,
            "one_question_per_control": len(lib),
            "reduction": round(1 - len(lib) / covered_total, 4),
        },
    }


def review_sheet(path: Path) -> int:
    titles = {fid: {r["id"]: r["title"] for r in cat["requirements"]} for fid, cat in controls.catalogues().items()}
    rows = 0
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            ["control_id", "control", "framework", "requirement", "requirement_title", "reviewer_agrees", "note"]
        )
        for c in controls.library()["controls"]:
            for fid in controls.FRAMEWORK_ORDER:
                for ref in c["mappings"][fid]:
                    w.writerow([c["id"], c["title"], fid, ref, titles[fid][ref], "", ""])
                    rows += 1
    return rows


if __name__ == "__main__":
    print(json.dumps(metrics(), indent=2))
    print("review rows:", review_sheet(ROOT / "app" / "data" / "mapping_review.csv"))
