"""Assessment history, trends and industry benchmarks (feature 16).

* **History.** Saving an assessment stores a snapshot: the label for every
  control, the overall score (mean framework readiness, 0-100), the score of
  each of the 12 domains and readiness per framework. Consecutive snapshots
  give the change per domain ("Incident response improved from 38 to 63").
  Changes smaller than ``TREND_MIN_CHANGE`` points overall, or
  ``TREND_MIN_CHANGE_DOMAIN`` for one domain, are marked as within measurement
  noise: rewording answers and grading errors alone move scores that much
  (see ``eval/README.md``).
* **Benchmarks.** Each organisation states its industry and size. Peers are
  the other organisations in the same group that share their results
  (``share_benchmark``, on by default, can be turned off). Only the latest
  snapshot per organisation counts, and only aggregates are returned: the
  peer mean (with its 95% interval) and median per domain and the
  organisation's percentile. A group
  is shown only with at least ``BENCHMARK_MIN_PEERS`` peers. Otherwise the
  comparison widens to the industry, then the size band, then everyone.
"""

from __future__ import annotations

import json
import statistics
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.config import get_settings
from app.db import session_scope
from app.services import controls

INDUSTRIES = (
    "energy",
    "financial services",
    "healthcare",
    "higher education",
    "legal services",
    "logistics",
    "manufacturing",
    "public sector",
    "retail",
    "software",
    "other",
)
SIZES = {"small": "1-249 employees", "medium": "250-999 employees", "large": "1,000+ employees"}


class NotFound(LookupError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ---------------------------------------------------------------- profile


def get_profile(tenant_id: str) -> dict:
    from app.models import OrgProfile

    with session_scope() as session:
        p = session.get(OrgProfile, tenant_id)
        if p is None:
            return {"industry": None, "size": None, "share_benchmark": True}
        return {"industry": p.industry, "size": p.size, "share_benchmark": p.share_benchmark}


def set_profile(tenant_id: str, industry: str, size: str, share_benchmark: bool = True) -> dict:
    from app.models import OrgProfile

    if industry not in INDUSTRIES:
        raise ValueError(f"industry must be one of {list(INDUSTRIES)}")
    if size not in SIZES:
        raise ValueError(f"size must be one of {list(SIZES)}")
    with session_scope() as session:
        p = session.get(OrgProfile, tenant_id)
        if p is None:
            p = OrgProfile(tenant_id=tenant_id)
            session.add(p)
        p.industry, p.size, p.share_benchmark, p.updated_at = industry, size, share_benchmark, _now()
    return get_profile(tenant_id)


# ---------------------------------------------------------------- snapshots


def scores(labels: dict[str, str]) -> dict:
    from app.services import plan, reports

    overall, frameworks = plan.score(labels)
    return {
        "score": round(overall, 1),
        "domains": {d["domain"]: d["score"] for d in reports.domain_scores(labels)},
        "frameworks": {f["framework"]: round(100 * f["readiness"], 1) for f in frameworks},
    }


def _row(s) -> dict:
    return {
        "id": s.id,
        "created_at": _aware(s.created_at).isoformat(),
        "answered": s.answered,
        "score": s.score,
        "domains": json.loads(s.domains_json),
        "frameworks": json.loads(s.frameworks_json),
    }


def save_snapshot(tenant_id: str) -> dict:
    """Snapshot the current answers. Saving unchanged answers again returns the latest snapshot."""
    from app.models import AssessmentSnapshot

    labels = {cid: r["label"] for cid, r in controls.latest_responses(tenant_id).items()}
    if not labels:
        raise ValueError("answer at least one question before saving the assessment")
    labels_json = json.dumps(labels, sort_keys=True)
    with session_scope() as session:
        last = session.scalars(
            select(AssessmentSnapshot)
            .where(AssessmentSnapshot.tenant_id == tenant_id)
            .order_by(AssessmentSnapshot.id.desc())
            .limit(1)
        ).first()
        if last is not None and last.labels_json == labels_json:
            return {**_row(last), "created": False}
        s = scores(labels)
        row = AssessmentSnapshot(
            tenant_id=tenant_id,
            labels_json=labels_json,
            answered=len(labels),
            score=s["score"],
            domains_json=json.dumps(s["domains"]),
            frameworks_json=json.dumps(s["frameworks"]),
        )
        session.add(row)
        session.flush()
        return {**_row(row), "created": True}


def _snapshots(session, tenant_id: str) -> list:
    from app.models import AssessmentSnapshot

    return session.scalars(
        select(AssessmentSnapshot).where(AssessmentSnapshot.tenant_id == tenant_id).order_by(AssessmentSnapshot.id)
    ).all()


def changes(before: dict, after: dict, min_change: float | None = None) -> list[dict]:
    """Per-domain change between two snapshots, largest first."""
    from app.services.reports import domain_name

    if min_change is None:
        min_change = get_settings().trend_min_change_domain
    out = []
    for d, new in after["domains"].items():
        old = before["domains"].get(d)
        if old is None:
            continue
        delta = round(new - old, 1)
        out.append(
            {
                "domain": d,
                "name": domain_name(d),
                "before": old,
                "after": new,
                "change": delta,
                "direction": "improved" if delta > 0 else ("declined" if delta < 0 else "unchanged"),
                "within_noise": abs(delta) < min_change,
            }
        )
    return sorted(out, key=lambda x: -abs(x["change"]))


def history(tenant_id: str) -> dict:
    with session_scope() as session:
        snaps = [_row(s) for s in _snapshots(session, tenant_id)]
    settings = get_settings()
    min_change = settings.trend_min_change
    for prev, cur in zip(snaps, snaps[1:], strict=False):
        cur["change"] = round(cur["score"] - prev["score"], 1)
        cur["change_within_noise"] = abs(cur["change"]) < min_change
    latest = {}
    if len(snaps) >= 2:
        latest = {
            "from": snaps[-2]["created_at"],
            "to": snaps[-1]["created_at"],
            "score_change": snaps[-1]["change"],
            "domains": changes(snaps[-2], snaps[-1], settings.trend_min_change_domain),
        }
    return {
        "snapshots": snaps,
        "latest_changes": latest,
        "min_change": min_change,
        "min_change_domain": settings.trend_min_change_domain,
    }


# ---------------------------------------------------------------- benchmarks


def _latest_shared(session) -> list[tuple]:
    """(tenant, industry, size, snapshot) for the latest snapshot of every organisation that shares results."""
    from app.models import AssessmentSnapshot, OrgProfile

    newest = (
        select(AssessmentSnapshot.tenant_id, func.max(AssessmentSnapshot.id).label("max_id"))
        .group_by(AssessmentSnapshot.tenant_id)
        .subquery()
    )
    rows = session.execute(
        select(OrgProfile, AssessmentSnapshot)
        .join(newest, newest.c.tenant_id == OrgProfile.tenant_id)
        .join(AssessmentSnapshot, AssessmentSnapshot.id == newest.c.max_id)
        .where(OrgProfile.share_benchmark.is_(True))
    ).all()
    return [(p.tenant_id, p.industry, p.size, s) for p, s in rows]


def _ci95(values: list[float]) -> float:
    """Half-width of the normal-approximation 95% interval of the mean."""
    return round(1.96 * statistics.stdev(values) / len(values) ** 0.5, 1) if len(values) > 1 else 0.0


def _percentile(value: float, others: list[float]) -> int:
    """Share of peers scoring below (ties count half), 0-100."""
    below = sum(o < value for o in others) + 0.5 * sum(o == value for o in others)
    return round(100 * below / len(others))


def benchmark(tenant_id: str) -> dict:
    from app.services.reports import domain_name

    k = get_settings().benchmark_min_peers
    profile = get_profile(tenant_id)
    with session_scope() as session:
        own = _snapshots(session, tenant_id)
        population = _latest_shared(session)
    if not own:
        return {"available": False, "reason": "Save an assessment first."}
    if not profile["industry"]:
        return {"available": False, "reason": "Set your industry and size first."}
    mine = _row(own[-1])
    peers_all = [(ind, size, _row(s)) for t, ind, size, s in population if t != tenant_id]
    levels = (
        ("industry and size", lambda i, s: i == profile["industry"] and s == profile["size"]),
        ("industry", lambda i, s: i == profile["industry"]),
        ("size", lambda i, s: s == profile["size"]),
        ("all organisations", lambda i, s: True),
    )
    candidates = ((level, [r for i, s, r in peers_all if match(i, s)]) for level, match in levels)
    found = next(((level, peers) for level, peers in candidates if len(peers) >= k), None)
    if found is None:
        return {"available": False, "reason": f"Fewer than {k} organisations share results yet.", "min_peers": k}
    level, peers = found
    group = {
        "industry and size": f"{profile['industry']}, {SIZES[profile['size']]}",
        "industry": profile["industry"],
        "size": SIZES[profile["size"]],
        "all organisations": "all organisations",
    }[level]
    scores_ = [p["score"] for p in peers]
    domains = []
    for d, v in mine["domains"].items():
        vals = [p["domains"][d] for p in peers if d in p["domains"]]
        domains.append(
            {
                "domain": d,
                "name": domain_name(d),
                "score": v,
                "peer_mean": round(statistics.mean(vals), 1),
                "peer_mean_ci95": _ci95(vals),
                "peer_median": round(statistics.median(vals), 1),
                "percentile": _percentile(v, vals),
            }
        )
    return {
        "available": True,
        "level": level,
        "group": group,
        "peers": len(peers),
        "min_peers": k,
        "score": mine["score"],
        "peer_mean": round(statistics.mean(scores_), 1),
        "peer_mean_ci95": _ci95(scores_),
        "peer_median": round(statistics.median(scores_), 1),
        "percentile": _percentile(mine["score"], scores_),
        "domains": domains,
    }


# ---------------------------------------------------------------- metrics


def metrics(tenant_id: str, repeat_after_days: int = 7) -> dict:
    """This organisation's score changes, and platform-wide benchmark groups and repeat rate (aggregates only)."""
    from app.models import AssessmentSnapshot

    k = get_settings().benchmark_min_peers
    with session_scope() as session:
        own = [_row(s) for s in _snapshots(session, tenant_id)]
        population = _latest_shared(session)
        firsts_lasts = session.execute(
            select(
                AssessmentSnapshot.tenant_id,
                func.min(AssessmentSnapshot.created_at),
                func.max(AssessmentSnapshot.created_at),
            ).group_by(AssessmentSnapshot.tenant_id)
        ).all()
    deltas = [b["score"] - a["score"] for a, b in zip(own, own[1:], strict=False)]
    groups: dict[tuple, int] = {}
    for _, ind, size, _s in population:
        groups[(ind, size)] = groups.get((ind, size), 0) + 1
    returned = sum(_aware(last) - _aware(first) >= timedelta(days=repeat_after_days) for _, first, last in firsts_lasts)
    return {
        "assessments": len(own),
        "score_change_last": round(deltas[-1], 1) if deltas else None,
        "score_change_total": round(own[-1]["score"] - own[0]["score"], 1) if len(own) > 1 else None,
        "score_change_mean": round(statistics.mean(deltas), 1) if deltas else None,
        "benchmark_groups": sum(n > k for n in groups.values()),  # every member then has k peers
        "benchmark_groups_total": len(groups),
        "organisations_assessed": len(firsts_lasts),
        "repeat_rate": round(returned / len(firsts_lasts), 3) if firsts_lasts else None,
        "repeat_after_days": repeat_after_days,
    }
