"""Feature 16: trends and benchmarks.

1. **Measurement noise / smallest real change.** An organisation that changes
   nothing and is assessed twice still gets slightly different scores, because
   answers are worded differently and the grader makes mistakes. The rules
   grader's confusion matrix on the hand-written held-out answers (gold yes /
   partial / no) gives P(graded label | true label). For each held-out synthetic
   organisation (true labels from its control states), two assessments are
   simulated by sampling each control's graded label from that matrix. The
   95th percentile of |score difference| is the smallest change that is
   unlikely to be noise (sets ``TREND_MIN_CHANGE``).
2. **Benchmark groups.** With the held-out organisations as the population,
   how many industry x size groups have enough peers (``BENCHMARK_MIN_PEERS``)
   and at which level each organisation gets its comparison.
3. **Precision of peer averages.** Bootstrap 95% interval half-width of the
   peer mean score for groups of 5 to 50 organisations.

Change in score between real assessments and the repeat-assessment rate come
from use (``GET /history/metrics``) and are not simulated.

    python -m cyberai_eval.history_eval --out reports/history.json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections import Counter
from pathlib import Path

from cyberai_eval import synth
from cyberai_eval.answers import load_answers
from cyberai_eval.paths import HELDOUT_ANSWERS_PATH
from cyberai_eval.run import SPLITS, SYNTH_DIR
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)
from cyberai_eval.tasks import STATE_TO_LABEL

GOLD = ("yes", "partial", "no")


def confusion() -> dict[str, dict[str, float]]:
    from app.services import grading

    counts: dict[str, Counter] = {g: Counter() for g in GOLD}
    for r in load_answers(HELDOUT_ANSWERS_PATH):
        if r["label"] in GOLD:
            counts[r["label"]][grading.grade(r["question"], r["answer"], strategy="rules").label] += 1
    return {g: {k: v / sum(c.values()) for k, v in c.items()} for g, c in counts.items()}


def _sample(labels: dict[str, str], conf: dict, rng: random.Random) -> dict[str, str]:
    out = {}
    for cid, lab in labels.items():
        row = conf[lab]
        out[cid] = rng.choices(list(row), weights=list(row.values()))[0]
    return out


def noise(docs: list[dict], conf: dict, repeats: int, seed: int = 16) -> dict:
    from app.services import history

    rng = random.Random(seed)
    overall, domain, bias = [], [], []
    for d in docs:
        truth = {c: STATE_TO_LABEL[s] for c, s in d["control_states"].items()}
        true_score = history.scores(truth)["score"]
        for _ in range(repeats):
            a, b = history.scores(_sample(truth, conf, rng)), history.scores(_sample(truth, conf, rng))
            overall.append(abs(a["score"] - b["score"]))
            domain += [abs(a["domains"][k] - b["domains"][k]) for k in a["domains"]]
            bias.append(a["score"] - true_score)

    def q(xs: list[float], p: float) -> float:
        return sorted(xs)[min(len(xs) - 1, int(p * len(xs)))]

    return {
        "organisations": len(docs),
        "repeats": repeats,
        "overall": {"median": statistics.median(overall), "p90": q(overall, 0.9), "p95": q(overall, 0.95)},
        "domain": {"median": statistics.median(domain), "p90": q(domain, 0.9), "p95": q(domain, 0.95)},
        "graded_minus_true_score_mean": statistics.mean(bias),
    }


def groups(docs: list[dict], k: int) -> dict:
    sizes = Counter((d["industry"], d["size"]) for d in docs)
    ind = Counter(d["industry"] for d in docs)
    siz = Counter(d["size"] for d in docs)
    level = Counter()
    for d in docs:  # peers exclude the organisation itself
        if sizes[(d["industry"], d["size"])] - 1 >= k:
            level["industry and size"] += 1
        elif ind[d["industry"]] - 1 >= k:
            level["industry"] += 1
        elif siz[d["size"]] - 1 >= k:
            level["size"] += 1
        else:
            level["all organisations"] += 1
    return {
        "min_peers": k,
        "organisations": len(docs),
        "industry_size_groups": len(sizes),
        "groups_with_enough_peers": sum(n - 1 >= k for n in sizes.values()),
        "group_size_median": statistics.median(sizes.values()),
        "comparison_level": {
            lv: level[lv] / len(docs) for lv in ("industry and size", "industry", "size", "all organisations")
        },
    }


def precision(docs: list[dict], sizes=(5, 10, 20, 50), draws: int = 2000, seed: int = 16) -> list[dict]:
    from app.services import history

    rng = random.Random(seed)
    population = [history.scores({c: STATE_TO_LABEL[s] for c, s in d["control_states"].items()})["score"] for d in docs]
    out = []
    for n in sizes:
        means = sorted(statistics.mean(rng.sample(population, n)) for _ in range(draws))
        out.append({"peers": n, "ci95_half_width": (means[int(0.975 * draws)] - means[int(0.025 * draws)]) / 2})
    return out


def to_markdown(r: dict) -> str:
    n, g = r["noise"], r["groups"]
    lines = [
        "# Trends and benchmarks",
        "",
        "## Smallest change that is not measurement noise",
        "",
        f"{n['organisations']} held-out synthetic organisations, each assessed twice {n['repeats']} times with nothing "
        "changed; graded labels sampled from the rules grader's confusion matrix on hand-written answers.",
        "",
        "| Score | Median difference | 90th percentile | 95th percentile |",
        "|---|---|---|---|",
        f"| Overall (0-100) | {n['overall']['median']:.1f} | {n['overall']['p90']:.1f} | {n['overall']['p95']:.1f} |",
        f"| One domain (0-100) | {n['domain']['median']:.1f} | {n['domain']['p90']:.1f} | {n['domain']['p95']:.1f} |",
        "",
        f"Grading errors move the overall score by {n['graded_minus_true_score_mean']:+.1f} points on average "
        "(graded minus true).",
        "",
        "Confusion matrix (rows: true label, columns: graded label):",
        "",
        "| True | " + " | ".join(GOLD + ("unknown",)) + " |",
        "|---|" + "---|" * (len(GOLD) + 1),
    ]
    for t, row in r["confusion"].items():
        lines.append(f"| {t} | " + " | ".join(f"{row.get(x, 0):.2f}" for x in GOLD + ("unknown",)) + " |")
    lines += [
        "",
        "## Benchmark groups",
        "",
        f"{g['organisations']} organisations in {g['industry_size_groups']} industry x size groups (median "
        f"{g['group_size_median']} each); {g['groups_with_enough_peers']} groups give every member at least "
        f"{g['min_peers']} peers. Comparison level: "
        + ", ".join(f"{k} {v:.0%}" for k, v in g["comparison_level"].items())
        + ".",
        "",
        "## Precision of peer averages",
        "",
        "| Peers | 95% interval of the peer mean (±points) |",
        "|---|---|",
    ]
    lines += [f"| {p['peers']} | {p['ci95_half_width']:.1f} |" for p in r["precision"]]
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="holdout", choices=SPLITS)
    p.add_argument("--repeats", type=int, default=20)
    p.add_argument("--min-peers", type=int, default=5)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    first, last, _ = SPLITS[a.split]
    docs = synth.load_corpus(SYNTH_DIR)[first:last]
    conf = confusion()
    report = {
        "confusion": conf,
        "noise": noise(docs, conf, a.repeats),
        "groups": groups(docs, a.min_peers),
        "precision": precision(docs),
    }
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
