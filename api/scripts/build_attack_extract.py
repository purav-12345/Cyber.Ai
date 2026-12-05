"""Build the compact ATT&CK + D3FEND extract the knowledge graph loads.

Downloads (or reads, with --attack/--d3fend) MITRE ATT&CK Enterprise (STIX 2.1,
github.com/mitre/cti) and the D3FEND ontology, keeps the parts the graph uses
and writes api/app/data/attack/attack_extract.json:

* techniques and sub-techniques (not revoked or deprecated) with tactics
* mitigations and their ``mitigates`` relationships to techniques
* threat groups (intrusion sets) and the techniques they are known to use
* for each mitigation, the related D3FEND defensive techniques

ATT&CK: (c) The MITRE Corporation, reproduced under the ATT&CK Terms of Use.
D3FEND: (c) The MITRE Corporation, MIT licence.

    python scripts/build_attack_extract.py [--attack enterprise-attack.json] [--d3fend d3fend.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

ATTACK_URL = "https://raw.githubusercontent.com/mitre/cti/master/enterprise-attack/enterprise-attack.json"
D3FEND_URL = "https://d3fend.mitre.org/ontologies/d3fend.json"
OUT = Path(__file__).resolve().parents[1] / "app" / "data" / "attack" / "attack_extract.json"


def _load(path: str | None, url: str) -> tuple[dict, str]:
    raw = Path(path).read_bytes() if path else urllib.request.urlopen(url, timeout=120).read()  # noqa: S310
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def _active(o: dict) -> bool:
    return not o.get("revoked") and not o.get("x_mitre_deprecated")


def _attack_id(o: dict) -> str | None:
    return next(
        (r["external_id"] for r in o.get("external_references", []) if r.get("source_name") == "mitre-attack"), None
    )


def build(attack: dict, d3fend: dict) -> dict:
    objs = [o for o in attack["objects"] if _active(o)]
    by_stix = {o["id"]: o for o in objs}
    techniques, mitigations, groups = {}, {}, {}
    for o in objs:
        aid = _attack_id(o)
        if not aid:
            continue
        if o["type"] == "attack-pattern":
            techniques[aid] = {
                "name": o["name"],
                "tactics": sorted(
                    p["phase_name"]
                    for p in o.get("kill_chain_phases", [])
                    if p.get("kill_chain_name") == "mitre-attack"
                ),
                "parent": aid.split(".")[0] if "." in aid else None,
            }
        elif o["type"] == "course-of-action" and aid.startswith("M"):
            mitigations[aid] = {"name": o["name"], "mitigates": [], "d3fend": []}
        elif o["type"] == "intrusion-set":
            groups[aid] = {"name": o["name"], "uses": []}
    for r in objs:
        if r["type"] != "relationship":
            continue
        src, dst = by_stix.get(r["source_ref"]), by_stix.get(r["target_ref"])
        if not src or not dst or dst["type"] != "attack-pattern":
            continue
        s_id, t_id = _attack_id(src), _attack_id(dst)
        if t_id not in techniques:
            continue
        if r["relationship_type"] == "mitigates" and s_id in mitigations:
            mitigations[s_id]["mitigates"].append(t_id)
        elif r["relationship_type"] == "uses" and s_id in groups:
            groups[s_id]["uses"].append(t_id)

    graph = {n["@id"]: n for n in d3fend["@graph"]}
    for node in d3fend["@graph"]:
        mid = node["@id"].removeprefix("d3f:")
        if mid not in mitigations:
            continue
        related = node.get("d3f:related", [])
        for ref in related if isinstance(related, list) else [related]:
            target = graph.get(ref["@id"], {})
            label = target.get("rdfs:label", ref["@id"].removeprefix("d3f:"))
            d3_id = target.get("d3f:d3fend-id")
            mitigations[mid]["d3fend"].append({"id": d3_id, "name": label if isinstance(label, str) else label[0]})
    for m in mitigations.values():
        m["mitigates"] = sorted(set(m["mitigates"]))
        m["d3fend"] = sorted({(d["id"] or "", d["name"]) for d in m["d3fend"]})
        m["d3fend"] = [{"id": i or None, "name": n} for i, n in m["d3fend"]]
    for g in groups.values():
        g["uses"] = sorted(set(g["uses"]))
    return {
        "techniques": dict(sorted(techniques.items())),
        "mitigations": dict(sorted(mitigations.items())),
        "groups": dict(sorted(groups.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attack")
    parser.add_argument("--d3fend")
    args = parser.parse_args()
    attack, attack_sha = _load(args.attack, ATTACK_URL)
    d3fend, d3fend_sha = _load(args.d3fend, D3FEND_URL)
    matrix = next(o for o in attack["objects"] if o["type"] == "x-mitre-matrix")
    data = {
        "source": {
            "attack": {"url": ATTACK_URL, "sha256": attack_sha, "modified": matrix.get("modified")},
            "d3fend": {"url": D3FEND_URL, "sha256": d3fend_sha},
            "notice": "MITRE ATT&CK and D3FEND (c) The MITRE Corporation. ATT&CK is reproduced under the "
            "ATT&CK Terms of Use (https://attack.mitre.org/resources/legal-and-branding/terms-of-use/); "
            "D3FEND is MIT-licensed.",
        },
        **build(attack, d3fend),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=0, sort_keys=False) + "\n")
    print({k: len(data[k]) for k in ("techniques", "mitigations", "groups")}, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
