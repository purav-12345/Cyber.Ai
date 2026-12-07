"""Build (or rebuild) the committed evaluation datasets deterministically.

python -m cyberai_eval.build --docs 300
"""

from __future__ import annotations

import argparse
import shutil

from cyberai_eval import answers, synth
from cyberai_eval.paths import ANSWERS_PATH, SYNTH_DIR


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=int, default=300)
    parser.add_argument("--seed", type=int, default=2025)
    args = parser.parse_args()

    shutil.rmtree(SYNTH_DIR / "docs", ignore_errors=True)
    docs = synth.generate_corpus(args.docs, SYNTH_DIR, seed=args.seed)
    items = answers.write_answers(ANSWERS_PATH, seed=args.seed)
    gaps = sum(d["is_gap"] for doc in docs for d in doc.domains.values())
    passages = sum(len(doc.passages) for doc in docs)
    print(f"synthetic docs: {len(docs)}  passages: {passages}  domain gaps: {gaps}/{len(docs) * 12}")
    print(f"answers: {len(items)}")


if __name__ == "__main__":
    main()
