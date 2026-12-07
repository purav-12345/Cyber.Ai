"""Fit the adaptive-questioning model (feature 4) and write data/adaptive_model.json.

Trains on complete answer sets. Until real assessments exist, these are the
control states of the evaluation corpus's tuning split (synthetic documents
0-59; the held-out documents 60+ are never used here). Refit on real answers
once there are enough:

    python scripts/fit_adaptive_model.py [--classes 3]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

API = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(API), str(API.parent / "eval")]

from cyberai_eval import synth  # noqa: E402
from cyberai_eval.paths import SYNTH_DIR  # noqa: E402
from cyberai_eval.tasks import STATE_TO_LABEL  # noqa: E402

from app.services import adaptive, controls  # noqa: E402

TRAIN = slice(0, 60)  # the eval CI / tuning split


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--classes", type=int, default=3)
    parser.add_argument("--iters", type=int, default=200)
    args = parser.parse_args()
    lib = controls.controls()
    ids, domains = [c["id"] for c in lib], [c["domain"] for c in lib]
    docs = synth.load_corpus(SYNTH_DIR)[TRAIN]
    x = np.array(
        [[adaptive.LABELS.index(STATE_TO_LABEL[d["control_states"][cid]]) for cid in ids] for d in docs], dtype=int
    )
    model = adaptive.AdaptiveModel(ids, domains, k=args.classes).fit(x, iters=args.iters)
    data = {
        "_note": f"Fitted by scripts/fit_adaptive_model.py on {len(docs)} answer sets (eval tuning split).",
        **model.to_dict(),
    }
    adaptive.DATA.write_text(json.dumps(data) + "\n")
    print("class weights", model.pi.round(3), "P(domain addressed)", model.rho.round(3))


if __name__ == "__main__":
    main()
