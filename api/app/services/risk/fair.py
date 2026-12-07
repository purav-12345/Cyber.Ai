"""FAIR-style quantitative risk: expected annual loss by Monte Carlo simulation.

For each loss scenario (ransomware, account takeover, ...):

    loss events per year ~ Poisson(threat event frequency x vulnerability)
    vulnerability        = base vulnerability x prod_c (1 - effectiveness_c x credit_c)
    loss per event       = primary loss + (with probability p) secondary loss

Threat event frequency, base vulnerability and losses are ranges (min, most
likely, max) sampled from PERT distributions, as in FAIR. Credit comes from the
organisation's answers (yes = 1, partial = 0.5, otherwise 0), so fixing a
control lowers vulnerability for every scenario it affects. All scenarios share
the same random draws (common random numbers), so the reduction from fixing a
control is measured precisely rather than drowned in simulation noise.

The default scenarios in ``data/risk_scenarios.json`` are illustrative
calibration starting points, not industry statistics: replace the ranges with
your own estimates (FAIR's calibrated-estimate practice) before quoting the
numbers.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parents[2] / "data" / "risk_scenarios.json"
CREDIT = {"yes": 1.0, "partial": 0.5}


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    tef: tuple[float, float, float]  # threat events per year
    vulnerability: tuple[float, float, float]  # P(threat event -> loss event) with no controls
    controls: dict[str, float]  # control id -> effectiveness (0-1)
    primary_loss: tuple[float, float, float]
    secondary_loss: tuple[float, float, float]
    secondary_probability: float

    @classmethod
    def from_dict(cls, d: dict) -> Scenario:
        return cls(
            d["id"],
            d["name"],
            tuple(d["tef"]),
            tuple(d["vulnerability"]),
            dict(d["controls"]),
            tuple(d["primary_loss"]),
            tuple(d["secondary_loss"]),
            float(d["secondary_probability"]),
        )


@lru_cache(maxsize=1)
def default_scenarios() -> tuple[Scenario, ...]:
    return tuple(Scenario.from_dict(s) for s in json.loads(DATA.read_text())["scenarios"])


def pert(rng: np.random.Generator, low: float, mode: float, high: float, size: int, lam: float = 4.0) -> np.ndarray:
    """Beta-PERT samples on [low, high] with the given most likely value."""
    if high <= low:
        return np.full(size, float(low))
    a = 1 + lam * (mode - low) / (high - low)
    b = 1 + lam * (high - mode) / (high - low)
    return low + rng.beta(a, b, size) * (high - low)


class Simulation:
    """Pre-drawn randomness for all scenarios, re-used for every what-if."""

    def __init__(self, scenarios: tuple[Scenario, ...], n: int = 10_000, seed: int = 7) -> None:
        self.scenarios, self.n = scenarios, n
        rng = np.random.default_rng(seed)
        self._draws = []
        for s in scenarios:
            tef = pert(rng, *s.tef, n)
            vuln = pert(rng, *s.vulnerability, n)
            # Uniforms for the Poisson count (inverse CDF), so the count changes
            # smoothly and consistently with the rate across what-ifs.
            u_count = rng.random(n)
            max_events = 50
            primary = pert(rng, *s.primary_loss, n * max_events).reshape(n, max_events)
            secondary = pert(rng, *s.secondary_loss, n * max_events).reshape(n, max_events)
            has_secondary = rng.random((n, max_events)) < s.secondary_probability
            self._draws.append((tef, vuln, u_count, primary + secondary * has_secondary))

    @staticmethod
    def _poisson_inverse(rate: np.ndarray, u: np.ndarray, cap: int) -> np.ndarray:
        k = np.zeros(rate.shape, dtype=int)
        p = np.exp(-rate)
        cdf = p.copy()
        while True:
            more = (u > cdf) & (k < cap)
            if not more.any():
                return k
            k = np.where(more, k + 1, k)
            p = np.where(more, p * rate / np.maximum(k, 1), p)
            cdf = np.where(more, cdf + p, cdf)

    def control_factor(self, s: Scenario, labels: dict[str, str]) -> float:
        factor = 1.0
        for cid, eff in s.controls.items():
            factor *= 1 - eff * CREDIT.get(labels.get(cid, ""), 0.0)
        return factor

    def annual_losses(self, labels: dict[str, str]) -> np.ndarray:
        """n x scenarios matrix of simulated annual losses."""
        out = np.zeros((self.n, len(self.scenarios)))
        for j, (s, (tef, vuln, u, event_losses)) in enumerate(zip(self.scenarios, self._draws, strict=True)):
            rate = tef * vuln * self.control_factor(s, labels)
            k = self._poisson_inverse(rate, u, event_losses.shape[1])
            mask = np.arange(event_losses.shape[1])[None, :] < k[:, None]
            out[:, j] = (event_losses * mask).sum(axis=1)
        return out


def _summary(losses: np.ndarray) -> dict:
    return {
        "expected_annual_loss": float(losses.mean()),
        "p50": float(np.percentile(losses, 50)),
        "p90": float(np.percentile(losses, 90)),
        "p95": float(np.percentile(losses, 95)),
        "probability_of_any_loss": float((losses > 0).mean()),
    }


def exceedance_curve(total: np.ndarray, points: int = 20) -> list[dict]:
    """P(annual loss > x) for x on a log grid: the FAIR loss exceedance curve."""
    positive = total[total > 0]
    if positive.size == 0:
        return []
    grid = np.geomspace(max(positive.min(), 1.0), positive.max(), points)
    return [{"loss": float(x), "probability": float((total > x).mean())} for x in grid]


def assess(
    labels: dict[str, str],
    scenarios: tuple[Scenario, ...] | None = None,
    n: int = 10_000,
    seed: int = 7,
    top: int = 3,
) -> dict:
    """Expected annual loss now, and how much each missing control would remove."""
    started = time.perf_counter()
    scenarios = scenarios or default_scenarios()
    sim = Simulation(scenarios, n=n, seed=seed)
    base = sim.annual_losses(labels)
    total = base.sum(axis=1)
    candidates = sorted({c for s in scenarios for c in s.controls if CREDIT.get(labels.get(c, ""), 0.0) < 1})
    recommendations = []
    for cid in candidates:
        improved = sim.annual_losses({**labels, cid: "yes"}).sum(axis=1)
        reduction = float(total.mean() - improved.mean())
        if reduction > 0:
            recommendations.append({"control_id": cid, "eal_reduction": reduction, "eal_after": float(improved.mean())})
    recommendations.sort(key=lambda r: -r["eal_reduction"])
    best = [r["control_id"] for r in recommendations[:top]]
    after_top = sim.annual_losses({**labels, **dict.fromkeys(best, "yes")}).sum(axis=1) if best else total
    return {
        "simulations": n,
        "seed": seed,
        "total": _summary(total),
        "scenarios": [
            {
                "id": s.id,
                "name": s.name,
                **_summary(base[:, j]),
                "control_factor": round(sim.control_factor(s, labels), 4),
            }
            for j, s in enumerate(scenarios)
        ],
        "exceedance_curve": exceedance_curve(total),
        "recommendations": recommendations,
        "top_fixes": {"controls": best, "expected_annual_loss_after": float(after_top.mean())},
        "seconds": round(time.perf_counter() - started, 3),
    }


def reset() -> None:
    default_scenarios.cache_clear()
