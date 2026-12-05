"""Knowledge graph: assets, controls, ATT&CK mitigations, techniques, threat groups, D3FEND.

    (:AssetType)-[:PROTECTED_BY]->(:Control)-[:IMPLEMENTS]->(:Mitigation)
    (:Mitigation)-[:MITIGATES]->(:Technique)<-[:USES]-(:Group)
    (:Technique)-[:SUBTECHNIQUE_OF]->(:Technique)
    (:Mitigation)-[:RELATED_DEFENSE]->(:Defense)          (D3FEND)

The graph is built from the control library, ``data/attack/control_mitigations.json``
(which ATT&CK mitigations each control implements) and the ATT&CK / D3FEND
extract. With ``NEO4J_URI`` set it is loaded into Neo4j and queried with Cypher;
otherwise the same queries run on an in-memory copy, so the API works without
a database.

Exposure: a technique is *mitigated* when at least one of its mitigations is
implemented by a control answered "yes", *partially mitigated* when the best
is "partial", *exposed* when the library can mitigate it but none of those
controls is in place, and *out of scope* when no library control maps to any
of its mitigations (the library cannot say anything about it).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.config import get_settings
from app.services import controls

logger = logging.getLogger(__name__)
DATA = Path(__file__).resolve().parents[1] / "data" / "attack"
CREDIT = {"yes": 1.0, "partial": 0.5}
# Acronyms people use in questions that control titles spell out.
ALIASES = {
    "AUTH-01": "MFA 2FA two-factor",
    "AUTH-02": "passwords",
    "AUTH-04": "SSO",
    "NET-01": "firewall",
    "NET-03": "IDS IPS",
    "NET-04": "TLS VPN",
    "APP-01": "SDLC",
    "APP-04": "WAF",
    "CLOUD-01": "CSPM",
    "IAM-04": "PAM admin accounts",
    "DATA-03": "DLP",
    "LOG-01": "SIEM logging",
    "LOG-04": "EDR antivirus",
    "BCDR-01": "backup",
    "BCDR-03": "RTO RPO",
    "VULN-02": "patch patches",
}


@dataclass
class Graph:
    controls: dict[str, dict]
    asset_types: dict[str, str]  # domain -> asset type
    control_mitigations: dict[str, list[str]]
    mitigations: dict[str, dict]
    techniques: dict[str, dict]
    groups: dict[str, dict]
    source: dict
    technique_mitigations: dict[str, set[str]] = field(default_factory=dict)
    technique_groups: dict[str, set[str]] = field(default_factory=dict)
    mitigation_controls: dict[str, set[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for mid, m in self.mitigations.items():
            for t in m["mitigates"]:
                self.technique_mitigations.setdefault(t, set()).add(mid)
        for gid, g in self.groups.items():
            for t in g["uses"]:
                self.technique_groups.setdefault(t, set()).add(gid)
        for cid, mids in self.control_mitigations.items():
            for mid in mids:
                self.mitigation_controls.setdefault(mid, set()).add(cid)

    # ------------------------------------------------------------------ size and coverage
    def stats(self) -> dict:
        in_scope = self.in_scope_techniques()
        edges = {
            "PROTECTED_BY": len(self.controls),
            "IMPLEMENTS": sum(len(v) for v in self.control_mitigations.values()),
            "MITIGATES": sum(len(m["mitigates"]) for m in self.mitigations.values()),
            "USES": sum(len(g["uses"]) for g in self.groups.values()),
            "SUBTECHNIQUE_OF": sum(1 for t in self.techniques.values() if t["parent"]),
            "RELATED_DEFENSE": sum(len(m["d3fend"]) for m in self.mitigations.values()),
        }
        defenses = {d["name"] for m in self.mitigations.values() for d in m["d3fend"]}
        nodes = {
            "AssetType": len(set(self.asset_types.values())),
            "Control": len(self.controls),
            "Mitigation": len(self.mitigations),
            "Technique": len(self.techniques),
            "Group": len(self.groups),
            "Defense": len(defenses),
        }
        with_mitigation = {t for t in self.techniques if self.technique_mitigations.get(t)}
        return {
            "nodes": nodes,
            "edges": edges,
            "total_nodes": sum(nodes.values()),
            "total_edges": sum(edges.values()),
            "techniques": len(self.techniques),
            "techniques_with_attack_mitigation": len(with_mitigation),
            "techniques_mitigated_by_library": len(in_scope),
            "share_of_techniques_mitigated_by_library": round(len(in_scope) / len(self.techniques), 4),
            "share_of_mitigable_techniques_covered": round(len(in_scope) / len(with_mitigation), 4),
            "controls_mapped": sum(1 for v in self.control_mitigations.values() if v),
            "mitigations_used": len({m for v in self.control_mitigations.values() for m in v}),
            "attack_modified": self.source.get("attack", {}).get("modified"),
        }

    def in_scope_techniques(self) -> set[str]:
        return {
            t for t, mids in self.technique_mitigations.items() if any(self.mitigation_controls.get(m) for m in mids)
        }

    # ------------------------------------------------------------------ exposure
    def mitigation_status(self, labels: dict[str, str]) -> dict[str, float]:
        """Best credit among the controls implementing each mitigation (1 yes, 0.5 partial, 0 otherwise)."""
        return {
            mid: max((CREDIT.get(labels.get(c, ""), 0.0) for c in ctrls), default=0.0)
            for mid, ctrls in self.mitigation_controls.items()
        }

    def technique_status(self, labels: dict[str, str]) -> dict[str, str]:
        status = self.mitigation_status(labels)
        out = {}
        for t in self.techniques:
            mids = [m for m in self.technique_mitigations.get(t, ()) if m in status]
            if not mids:
                out[t] = "out_of_scope"
                continue
            best = max(status[m] for m in mids)
            out[t] = "mitigated" if best >= 1 else "partially_mitigated" if best > 0 else "exposed"
        return out

    def technique_info(self, t: str, why: list[str] | None = None) -> dict:
        info = self.techniques[t]
        groups = sorted(self.technique_groups.get(t, ()), key=lambda g: self.groups[g]["name"])
        out = {
            "id": t,
            "name": info["name"],
            "tactics": info["tactics"],
            "groups": len(groups),
            "example_groups": [self.groups[g]["name"] for g in groups[:5]],
        }
        if why is not None:
            out["path"] = why
        return out

    def exposure(self, labels: dict[str, str], limit: int = 50) -> dict:
        status = self.technique_status(labels)
        counts = {
            s: sum(v == s for v in status.values())
            for s in ("mitigated", "partially_mitigated", "exposed", "out_of_scope")
        }
        exposed = sorted(
            (t for t, s in status.items() if s == "exposed"),
            key=lambda t: (-len(self.technique_groups.get(t, ())), t),
        )
        missing = sorted(c for c in self.controls if self.control_mitigations.get(c) and labels.get(c) not in CREDIT)
        return {
            "counts": counts,
            "exposed": [self.technique_info(t, self.paths(t, labels)) for t in exposed[:limit]],
            "missing_controls": missing,
        }

    def paths(self, t: str, labels: dict[str, str]) -> list[str]:
        out = []
        for mid in sorted(self.technique_mitigations.get(t, ())):
            for cid in sorted(self.mitigation_controls.get(mid, ())):
                state = labels.get(cid, "unanswered")
                out.append(f"{cid} ({state}) -> {mid} {self.mitigations[mid]['name']} -> {t}")
        return out

    def impact_of_missing(self, control_id: str, labels: dict[str, str] | None = None) -> dict:
        """What an attacker gains if ``control_id`` is missing.

        ``techniques_mitigated``: every technique the control's mitigations address.
        ``techniques_opened``: those left with no implemented mitigation, given the
        organisation's other answers (``labels``; unanswered controls count as missing).
        """
        if control_id not in self.controls:
            raise controls.UnknownControl(control_id)
        labels = {k: v for k, v in (labels or {}).items() if k != control_id}
        mids = self.control_mitigations.get(control_id, [])
        mitigated = {t for m in mids for t in self.mitigations[m]["mitigates"]}
        with_control = self.technique_status({**labels, control_id: "yes"})
        without = self.technique_status({**labels, control_id: "no"})
        opened = {t for t in mitigated if with_control[t] != "exposed" and without[t] == "exposed"}

        def ranked(ts: set[str]) -> list[str]:
            return sorted(ts, key=lambda t: (-len(self.technique_groups.get(t, ())), t))

        groups = {g for t in opened for g in self.technique_groups.get(t, ())}
        return {
            "control": {"id": control_id, "title": self.controls[control_id]["title"]},
            "mitigations": [
                {"id": m, "name": self.mitigations[m]["name"], "d3fend": self.mitigations[m]["d3fend"]} for m in mids
            ],
            "techniques_mitigated": [self.technique_info(t) for t in ranked(mitigated)],
            "techniques_opened": [self.technique_info(t) for t in ranked(opened)],
            "groups_enabled": len(groups),
            "example_groups": [
                self.groups[g]["name"] for g in sorted(groups, key=lambda g: -len(self.groups[g]["uses"]))
            ][:10],
        }

    # ------------------------------------------------------------------ GraphRAG-style questions
    def resolve_controls(self, question: str, k: int = 2) -> list[str]:
        """Controls a question is about: BM25 over control titles and their mitigations' names."""
        from app.services.retrieval.bm25 import BM25

        ids = list(self.controls)
        texts = [
            " ".join(
                [self.controls[c]["title"], self.controls[c]["question"], ALIASES.get(c, "")]
                + [self.mitigations[m]["name"] for m in self.control_mitigations.get(c, [])]
            )
            for c in ids
        ]
        scores = BM25(texts).scores(question)
        ranked = sorted(range(len(ids)), key=lambda i: -scores[i])
        best = scores[ranked[0]] if ranked else 0
        return [ids[i] for i in ranked[:k] if scores[i] > 0 and scores[i] >= 0.6 * best]

    def ask(self, question: str, labels: dict[str, str] | None = None) -> dict:
        """Answer "what breaks if X is missing?" by graph traversal, with the evidence paths."""
        technique = re.search(r"\bT\d{4}(?:\.\d{3})?\b", question)
        if technique and technique.group(0) in self.techniques:
            return self._ask_technique(technique.group(0), labels or {})
        found = self.resolve_controls(question)
        if not found:
            return {
                "answer": "I could not match the question to a control in the library.",
                "controls": [],
                "results": [],
            }
        results = [self.impact_of_missing(c, labels) for c in found]
        lines = []
        for r in results:
            if not r["mitigations"]:
                lines.append(
                    f"{r['control']['title']} has no ATT&CK Enterprise mitigation, "
                    "so the graph cannot link it to techniques."
                )
                continue
            mitigated, opened = r["techniques_mitigated"], r["techniques_opened"]
            names = ", ".join(f"{x['id']} {x['name']}" for x in mitigated[:6])
            lines.append(
                f"{r['control']['title']} ({', '.join(m['id'] + ' ' + m['name'] for m in r['mitigations'])}) "
                f"mitigates {len(mitigated)} ATT&CK techniques, most used first: {names}"
                + (f" and {len(mitigated) - 6} more" if len(mitigated) > 6 else "")
                + f". With your other answers, {len(opened)} of them would have no mitigation in place"
                + (
                    f", leaving techniques used by {r['groups_enabled']} known groups such as "
                    f"{', '.join(r['example_groups'][:4])} unmitigated."
                    if opened
                    else "."
                )
            )
        return {"answer": " ".join(lines), "controls": found, "results": results}

    def _ask_technique(self, t: str, labels: dict[str, str]) -> dict:
        mids = sorted(self.technique_mitigations.get(t, ()))
        ctrls = sorted({c for m in mids for c in self.mitigation_controls.get(m, ())})
        status = self.technique_status(labels)[t] if labels else None
        info = self.technique_info(t, self.paths(t, labels))
        answer = (
            f"{t} {info['name']} is mitigated by "
            f"{', '.join(m + ' ' + self.mitigations[m]['name'] for m in mids) or 'no ATT&CK mitigation'}"
            + (f"; library controls: {', '.join(ctrls)}" if ctrls else "; no library control maps to it")
            + (f". Current status: {status.replace('_', ' ')}." if status else ".")
        )
        return {"answer": answer, "controls": ctrls, "results": [info]}


@lru_cache(maxsize=1)
def load() -> Graph:
    extract = json.loads((DATA / "attack_extract.json").read_text())
    mapping = json.loads((DATA / "control_mitigations.json").read_text())
    lib = {c["id"]: c for c in controls.controls()}
    return Graph(
        controls=lib,
        asset_types=mapping["asset_types"],
        control_mitigations={c: [m["mitigation"] for m in v] for c, v in mapping["controls"].items()},
        mitigations=extract["mitigations"],
        techniques=extract["techniques"],
        groups=extract["groups"],
        source=extract["source"],
    )


# ---------------------------------------------------------------------- Neo4j
_sync_lock = threading.Lock()
_synced: set[str] = set()


def neo4j_driver():
    settings = get_settings()
    if not settings.neo4j_uri:
        return None
    return _driver(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password)


@lru_cache(maxsize=2)
def _driver(uri: str, user: str, password: str):
    from neo4j import GraphDatabase

    return GraphDatabase.driver(uri, auth=(user, password))


def sync_to_neo4j(g: Graph | None = None) -> dict | None:
    """Load the graph into Neo4j (idempotent MERGEs). Returns counts, or None without Neo4j."""
    driver = neo4j_driver()
    if driver is None:
        return None
    g = g or load()
    with _sync_lock, driver.session() as s:
        for label in ("AssetType", "Control", "Mitigation", "Technique", "Group", "Defense"):
            s.run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE")
        s.run(
            "UNWIND $rows AS r MERGE (t:Technique {id: r.id}) SET t.name = r.name, t.tactics = r.tactics",
            rows=[{"id": t, "name": v["name"], "tactics": v["tactics"]} for t, v in g.techniques.items()],
        )
        s.run(
            "UNWIND $rows AS r MATCH (c:Technique {id: r.id}), (p:Technique {id: r.parent}) "
            "MERGE (c)-[:SUBTECHNIQUE_OF]->(p)",
            rows=[{"id": t, "parent": v["parent"]} for t, v in g.techniques.items() if v["parent"] in g.techniques],
        )
        s.run(
            "UNWIND $rows AS r MERGE (m:Mitigation {id: r.id}) SET m.name = r.name "
            "WITH m, r UNWIND r.techniques AS tid MATCH (t:Technique {id: tid}) MERGE (m)-[:MITIGATES]->(t)",
            rows=[{"id": m, "name": v["name"], "techniques": v["mitigates"]} for m, v in g.mitigations.items()],
        )
        s.run(
            "UNWIND $rows AS r MATCH (m:Mitigation {id: r.mitigation}) "
            "MERGE (d:Defense {id: r.id}) SET d.name = r.name MERGE (m)-[:RELATED_DEFENSE]->(d)",
            rows=[
                {"mitigation": m, "id": d["id"] or d["name"], "name": d["name"]}
                for m, v in g.mitigations.items()
                for d in v["d3fend"]
            ],
        )
        s.run(
            "UNWIND $rows AS r MERGE (g:Group {id: r.id}) SET g.name = r.name "
            "WITH g, r UNWIND r.techniques AS tid MATCH (t:Technique {id: tid}) MERGE (g)-[:USES]->(t)",
            rows=[{"id": k, "name": v["name"], "techniques": v["uses"]} for k, v in g.groups.items()],
        )
        s.run(
            "UNWIND $rows AS r MERGE (c:Control {id: r.id}) SET c.title = r.title, c.domain = r.domain "
            "MERGE (a:AssetType {id: r.asset}) MERGE (a)-[:PROTECTED_BY]->(c) "
            "WITH c, r UNWIND r.mitigations AS mid MATCH (m:Mitigation {id: mid}) MERGE (c)-[:IMPLEMENTS]->(m)",
            rows=[
                {
                    "id": cid,
                    "title": c["title"],
                    "domain": c["domain"],
                    "asset": g.asset_types[c["domain"]],
                    "mitigations": g.control_mitigations.get(cid, []),
                }
                for cid, c in g.controls.items()
            ],
        )
        nodes = s.run("MATCH (n) RETURN count(n) AS n").single()["n"]
        edges = s.run("MATCH ()-[r]->() RETURN count(r) AS n").single()["n"]
    return {"nodes": nodes, "edges": edges}


def ensure_synced() -> None:
    uri = get_settings().neo4j_uri
    if not uri or uri in _synced:
        return
    try:
        sync_to_neo4j()
        _synced.add(uri)
    except Exception:  # pragma: no cover - depends on a running database
        logger.exception("Could not load the knowledge graph into Neo4j; using the in-memory graph")


EXPOSED_CYPHER = """
MATCH (t:Technique)<-[:MITIGATES]-(m:Mitigation)<-[:IMPLEMENTS]-(:Control)
WITH DISTINCT t
WHERE NOT EXISTS {
  MATCH (t)<-[:MITIGATES]-(:Mitigation)<-[:IMPLEMENTS]-(c:Control) WHERE c.id IN $in_place
}
OPTIONAL MATCH (g:Group)-[:USES]->(t)
RETURN t.id AS id, t.name AS name, count(g) AS groups
ORDER BY groups DESC, id
"""


def exposed_via_neo4j(labels: dict[str, str]) -> list[dict] | None:
    """Exposed techniques computed in Neo4j (for cross-checking the in-memory graph)."""
    driver = neo4j_driver()
    if driver is None:
        return None
    ensure_synced()
    in_place = [c for c, label in labels.items() if label in CREDIT]
    with driver.session() as s:
        return [r.data() for r in s.run(EXPOSED_CYPHER, in_place=in_place)]


def backend() -> str:
    return "neo4j" if get_settings().neo4j_uri and get_settings().neo4j_uri in _synced else "memory"


def reset() -> None:
    load.cache_clear()
    _synced.clear()
