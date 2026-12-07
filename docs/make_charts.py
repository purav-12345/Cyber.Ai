"""Draw the README's charts from measured evaluation results (see eval/README.md for each source).

    python docs/make_charts.py        # writes docs/images/*.png

Every number below is copied from an evaluation report; the comment above each chart names it.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = Path(__file__).resolve().parent / "images"
BLUE, ORANGE = "#257de0", "#f47230"  # categorical slots 1 and 2 (validated palette)
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "text.color": TEXT,
        "axes.labelcolor": MUTED,
        "axes.edgecolor": GRID,
        "xtick.color": MUTED,
        "ytick.color": TEXT,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
    }
)


def _style(ax, xmax: float, fmt: str) -> None:
    ax.set_xlim(0, xmax)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", length=0)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt.format(v)))


def _label(ax, bars, fmt: str) -> None:
    for b in bars:
        w = b.get_width()
        ax.text(w + ax.get_xlim()[1] * 0.01, b.get_y() + b.get_height() / 2, fmt.format(w), va="center", fontsize=9)


def _save(fig, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / name, dpi=200, bbox_inches="tight")
    plt.close(fig)


def retrieval() -> None:
    # Feature 3, held-out split (240 synthetic documents, 8,095 queries): reports/holdout-retrieval.md
    systems = ["BM25", "Dense (bge-small)", "Hybrid (RRF)", "Hybrid + reranker"]
    recall5 = [0.850, 0.893, 0.892, 0.916]
    mrr = [0.752, 0.797, 0.799, 0.841]
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    y = range(len(systems))
    h = 0.36
    b1 = ax.barh([i - h / 2 - 0.01 for i in y], recall5, height=h, color=BLUE, label="Recall@5")
    b2 = ax.barh([i + h / 2 + 0.01 for i in y], mrr, height=h, color=ORANGE, label="MRR")
    ax.set_yticks(list(y), systems)
    ax.invert_yaxis()
    _style(ax, 1.0, "{:.1f}")
    _label(ax, b1, "{:.3f}")
    _label(ax, b2, "{:.3f}")
    ax.set_title("Document search on held-out documents (higher is better)", loc="left", fontsize=11)
    ax.legend(loc="lower right", frameon=False, ncols=2, bbox_to_anchor=(1, -0.28))
    _save(fig, "retrieval.png")


def grading() -> None:
    # Feature 5, the 118 hand-written held-out answers: reports/grading.md
    systems = ["Before (exact \"no\" match)", "Rules", "Cascade (rules, then LLM)", "Local LLM (Qwen2.5-1.5B Q4)"]
    accuracy = [0.407, 0.780, 0.907, 0.915]
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    bars = ax.barh(range(len(systems)), accuracy, height=0.55, color=BLUE)
    ax.set_yticks(range(len(systems)), systems)
    ax.invert_yaxis()
    _style(ax, 1.0, "{:.0%}")
    _label(ax, bars, "{:.1%}")
    ax.set_title("Answer grading: label accuracy on 118 held-out answers", loc="left", fontsize=11)
    _save(fig, "grading.png")


def models() -> None:
    # Feature 24, the same 118 answers, one grader per row: reports/finetune.md
    systems = ["Qwen2.5-0.5B, not fine-tuned", "Qwen2.5-0.5B, fine-tuned (LoRA)", "Qwen2.5-7B (teacher)", "Qwen2.5-1.5B (deployed)"]
    accuracy = [0.0, 0.814, 0.881, 0.907]
    seconds = [0.43, 1.72, 7.74, 2.24]
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    bars = ax.barh(range(len(systems)), accuracy, height=0.55, color=BLUE)
    ax.set_yticks(range(len(systems)), systems)
    ax.invert_yaxis()
    _style(ax, 1.15, "{:.0%}")
    for b, s in zip(bars, seconds, strict=True):
        ax.text(b.get_width() + 0.012, b.get_y() + b.get_height() / 2, f"{b.get_width():.1%}  ·  {s:.2f} s/answer",
                va="center", fontsize=9)
    ax.set_title("Grading models: accuracy and median time per answer (4 vCPUs)", loc="left", fontsize=11)
    _save(fig, "models.png")


def mlops() -> None:
    # Features 33, 35 and 36: reports/shared-cache.json, reports/scaling.json, eval/README.md (feature 36)
    panels = [
        ("Redis shared cache (feature 33)\nsecond instance, benchmark time (s) ↓", 27.1, 0.51, "{:g} s"),
        ("4 API processes (feature 35)\nsearches per second ↑", 7.0, 14.7, "{:.1f}/s"),
        ("DVC pipeline (feature 36)\nrerun with nothing changed (s) ↓", 105.0, 1.0, "{:g} s"),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(9.6, 2.5))
    for ax, (title, before, after, fmt) in zip(axes, panels, strict=True):
        bars = ax.barh([0, 1], [before, after], height=0.6, color=[ORANGE, BLUE])
        ax.set_yticks([0, 1], ["Before", "After"])
        ax.invert_yaxis()
        _style(ax, max(before, after) * 1.35, "{:g}")
        _label(ax, bars, fmt)
        ax.set_title(title, loc="left", fontsize=9.5)
    fig.tight_layout(w_pad=2.5)
    _save(fig, "mlops.png")


if __name__ == "__main__":
    retrieval()
    grading()
    models()
    mlops()
    print("wrote", sorted(p.name for p in OUT.glob("*.png")))
