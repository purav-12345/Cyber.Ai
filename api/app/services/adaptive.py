"""Adaptive questioning with a stopping rule (feature 4).

A latent-class model of how organisations answer the control library:

* each organisation belongs to one of K maturity profiles (class ``k``);
* within a profile, each domain is either *addressed* (its controls are answered
  yes / partial / no with profile-specific probabilities) or *not addressed*
  at all (its controls are mostly "no");
* answers are independent given the profile and the domain state.

After every answer the posterior over profiles and domain states gives, for
each domain, the expected readiness score (mean control credit: yes = 1,
partial = 0.5, no = 0) and its variance. The next question is the one whose
answer is expected to shrink the risk-weighted variance the most (information
gain, as in computerised adaptive testing). The assessment stops when every
domain's standard deviation is below ``max_std``; unanswered controls are then
reported as estimates, never as answers.

Parameters are fitted with EM (``fit``) and stored in ``data/adaptive_model.json``
by ``scripts/fit_adaptive_model.py``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parents[1] / "data" / "adaptive_model.json"
LABELS = ("yes", "partial", "no")
CREDIT = np.array([1.0, 0.5, 0.0])
UNANSWERED = -1


class AdaptiveModel:
    def __init__(self, control_ids: list[str], control_domains: list[str], k: int = 3, seed: int = 0) -> None:
        self.control_ids = list(control_ids)
        self.domains = list(dict.fromkeys(control_domains))
        self.didx = np.array([self.domains.index(d) for d in control_domains])
        self.k = k
        n_c, n_d = len(self.control_ids), len(self.domains)
        rng = np.random.default_rng(seed)
        self.pi = np.full(k, 1 / k)
        self.rho = np.full(k, 0.8)
        self.theta = rng.dirichlet(np.ones(3) * 2, size=(k, n_c))  # k x C x 3
        self.phi = np.tile([0.02, 0.03, 0.95], (n_c, 1))  # C x 3
        self._n_d = np.bincount(self.didx, minlength=n_d)

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return {
            "control_ids": self.control_ids,
            "control_domains": [self.domains[i] for i in self.didx],
            "k": self.k,
            "pi": self.pi.round(6).tolist(),
            "rho": self.rho.round(6).tolist(),
            "theta": self.theta.round(6).tolist(),
            "phi": self.phi.round(6).tolist(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> AdaptiveModel:
        m = cls(data["control_ids"], data["control_domains"], data["k"])
        m.pi, m.rho = np.array(data["pi"]), np.array(data["rho"])
        m.theta, m.phi = np.array(data["theta"]), np.array(data["phi"])
        return m

    def encode(self, answers: dict[str, str]) -> np.ndarray:
        """Label per control id -> observation vector (unknown ids and labels are ignored)."""
        obs = np.full(len(self.control_ids), UNANSWERED)
        for i, cid in enumerate(self.control_ids):
            label = answers.get(cid)
            if label in LABELS:
                obs[i] = LABELS.index(label)
            elif label == "unknown":
                obs[i] = LABELS.index("no")  # "don't know" earns no credit
        return obs

    # ------------------------------------------------------------------ inference
    def posterior(self, obs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(P(class | obs), P(domain addressed | class, obs)) as (k,), (k x D)."""
        n_d = len(self.domains)
        log_l1 = np.zeros((self.k, n_d))
        log_l0 = np.zeros(n_d)
        seen = np.flatnonzero(obs >= 0)
        np.add.at(log_l1.T, self.didx[seen], np.log(self.theta[:, seen, obs[seen]]).T)
        np.add.at(log_l0, self.didx[seen], np.log(self.phi[seen, obs[seen]]))
        a = np.log(self.rho)[:, None] + log_l1
        b = np.log1p(-self.rho)[:, None] + log_l0[None, :]
        log_mix = np.logaddexp(a, b)
        log_w = np.log(self.pi) + log_mix.sum(axis=1)
        w = np.exp(log_w - log_w.max())
        return w / w.sum(), np.exp(a - log_mix)

    def domain_moments(self, obs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Posterior mean and variance of every domain's score."""
        w, s = self.posterior(obs)
        unseen = obs < 0
        m1 = self.theta @ CREDIT  # k x C
        v1 = self.theta @ CREDIT**2 - m1**2
        m0 = self.phi @ CREDIT
        v0 = self.phi @ CREDIT**2 - m0**2
        n_d = len(self.domains)
        fixed = np.bincount(self.didx, weights=np.where(unseen, 0.0, CREDIT[np.maximum(obs, 0)]), minlength=n_d)

        def by_domain(values: np.ndarray) -> np.ndarray:  # sum over unseen controls per domain
            return np.stack(
                [np.bincount(self.didx, weights=row * unseen, minlength=n_d) for row in np.atleast_2d(values)]
            )

        mean1, var1 = (fixed + by_domain(m1)) / self._n_d, by_domain(v1) / self._n_d**2  # k x D
        mean0, var0 = (fixed + by_domain(m0)[0]) / self._n_d, by_domain(v0)[0] / self._n_d**2  # D
        p1 = w[:, None] * s
        p0 = w[:, None] * (1 - s)
        mean = (p1 * mean1).sum(0) + (p0 * mean0).sum(0)
        second = (p1 * (var1 + mean1**2)).sum(0) + (p0 * (var0 + mean0**2)).sum(0)
        return mean, np.maximum(second - mean**2, 0.0)

    def predictive(self, obs: np.ndarray, i: int) -> np.ndarray:
        """P(answer to control i | obs) over LABELS."""
        w, s = self.posterior(obs)
        d = self.didx[i]
        p = (w[:, None] * (s[:, d, None] * self.theta[:, i] + (1 - s[:, d, None]) * self.phi[i][None])).sum(0)
        return p / p.sum()

    def next_question(self, obs: np.ndarray, weights: np.ndarray | None = None) -> int | None:
        """Unanswered control with the largest expected drop in weighted domain variance."""
        weights = np.ones(len(self.domains)) if weights is None else weights
        _, var = self.domain_moments(obs)
        current = float((weights * var).sum())
        best, best_gain = None, 0.0
        for i in np.flatnonzero(obs < 0):
            if var[self.didx[i]] <= 1e-9:
                continue
            p = self.predictive(obs, i)
            expected = 0.0
            for v in range(3):
                o = obs.copy()
                o[i] = v
                expected += p[v] * float((weights * self.domain_moments(o)[1]).sum())
            gain = current - expected
            if best is None or gain > best_gain:
                best, best_gain = int(i), gain
        return best

    # ------------------------------------------------------------------ learning
    def fit(self, x: np.ndarray, iters: int = 100, alpha: float = 1.0) -> AdaptiveModel:
        """EM on complete answer vectors ``x`` (N x C label indices)."""
        n = len(x)
        onehot = np.eye(3)[x]  # N x C x 3
        for _ in range(iters):
            post = [self.posterior(row) for row in x]
            r = np.stack([p[0] for p in post])  # N x k
            s = np.stack([p[1] for p in post])  # N x k x D
            self.pi = (r.sum(0) + alpha) / (n + alpha * self.k)
            self.rho = ((r[:, :, None] * s).sum((0, 2)) + alpha) / (r.sum(0) * len(self.domains) + 2 * alpha)
            wa = r[:, :, None] * s[:, :, self.didx]  # N x k x C
            self.theta = (np.einsum("nkc,ncv->kcv", wa, onehot) + alpha) / (wa.sum(0)[..., None] + 3 * alpha)
            wn = (r[:, :, None] * (1 - s[:, :, self.didx])).sum(1)  # N x C
            self.phi = (np.einsum("nc,ncv->cv", wn, onehot) + alpha) / (wn.sum(0)[:, None] + 3 * alpha)
        return self


@dataclass
class Plan:
    """Where an adaptive assessment stands after the answers so far."""

    next_control: str | None
    done: bool
    answered: int
    domain_estimates: list[dict]
    control_estimates: dict[str, dict]

    def to_dict(self) -> dict:
        return {
            "next_control": self.next_control,
            "done": self.done,
            "answered": self.answered,
            "domains": self.domain_estimates,
            "estimates": self.control_estimates,
        }


@lru_cache(maxsize=1)
def model() -> AdaptiveModel:
    return AdaptiveModel.from_dict(json.loads(DATA.read_text()))


def plan(
    answers: dict[str, str],
    max_std: float,
    weights: dict[str, float] | None = None,
    m: AdaptiveModel | None = None,
) -> Plan:
    m = m or model()
    obs = m.encode(answers)
    mean, var = m.domain_moments(obs)
    std = np.sqrt(var)
    w = np.array([(weights or {}).get(d, 1.0) for d in m.domains])
    done = bool((std <= max_std).all() or (obs >= 0).all())
    nxt = None if done else m.next_question(obs, w)
    if nxt is None:
        done = True
    estimates = {}
    for i, cid in enumerate(m.control_ids):
        if obs[i] < 0:
            p = m.predictive(obs, i)
            estimates[cid] = {"label": LABELS[int(p.argmax())], "probability": round(float(p.max()), 3)}
    return Plan(
        next_control=None if nxt is None else m.control_ids[nxt],
        done=done,
        answered=int((obs >= 0).sum()),
        domain_estimates=[
            {
                "domain": d,
                "score": round(float(mean[j]), 3),
                "std": round(float(std[j]), 3),
                "confident": bool(std[j] <= max_std),
            }
            for j, d in enumerate(m.domains)
        ],
        control_estimates=estimates,
    )


def reset() -> None:
    model.cache_clear()
