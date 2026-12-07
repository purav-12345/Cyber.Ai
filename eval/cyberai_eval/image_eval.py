"""Feature 32: the image with the models baked in, against the plain image.

Both images are built with the local LLM grader (``INSTALL_LLM=1``). Each is
started four ways: with network and without (``--network none``), and for each
the first requests are timed: an upload, a hybrid search with reranking, and
grading an answer. Requests run inside the container with curl, so the
no-network case needs no published port. A request "works" when it returns 200
and, for grading, when the local model produced the grade rather than the rules.

    python -m cyberai_eval.image_eval --out reports/image.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = (
    "Access control policy.\n\nAll staff use multi-factor authentication for email, VPN and cloud consoles. "
    "Access rights are reviewed every quarter by the system owners and removed within one day of leaving.\n\n"
    "Backups run nightly and a restore is tested every quarter.\n"
)
ANSWER = {
    "question": "Is multi-factor authentication enforced for remote access?",
    "answer": "We require MFA on the VPN and on email, enforced through our identity provider.",
}


def _sh(*cmd: str, check: bool = True) -> str:
    return subprocess.run(cmd, check=check, capture_output=True, text=True).stdout.strip()


def build(target: str) -> dict:
    t = time.perf_counter()
    subprocess.run(
        ["docker", "build", "--target", target, "--build-arg", "INSTALL_LLM=1", "-t", f"cyberai:{target}", "api"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    size = int(_sh("docker", "image", "inspect", "-f", "{{.Size}}", f"cyberai:{target}"))
    return {"build_seconds": round(time.perf_counter() - t), "size_mb": round(size / 2**20)}


def _curl(name: str, *args: str) -> tuple[int, dict, float]:
    t = time.perf_counter()
    out = subprocess.run(
        ["docker", "exec", name, "curl", "-s", "-m", "900", "-w", "\n%{http_code}", *args],
        capture_output=True,
        text=True,
    ).stdout
    seconds = time.perf_counter() - t
    body, _, code = out.rpartition("\n")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        data = {"raw": body[:300]}
    return int(code or 0), data, round(seconds, 1)


def run(target: str, network: bool) -> dict:
    name = f"img-eval-{target}-{'net' if network else 'offline'}"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    cmd = ["docker", "run", "-d", "--name", name, "-e", "AUTH_DISABLED=1", "-e", "ENABLE_LLM=0"]
    cmd += ["-e", "RATE_LIMIT_PER_MINUTE=100000"]
    if not network:
        cmd += ["--network", "none"]
    t = time.perf_counter()
    subprocess.run([*cmd, f"cyberai:{target}"], check=True, capture_output=True)
    try:
        for _ in range(600):
            code, _, _ = _curl(name, "http://127.0.0.1:8000/health")
            if code == 200:
                break
            time.sleep(0.5)
        out = {"started_seconds": round(time.perf_counter() - t, 1)}
        Path("/tmp/img-eval-doc.md").write_text(DOC)  # noqa: S108  (copied into the container)
        subprocess.run(["docker", "cp", "/tmp/img-eval-doc.md", f"{name}:/tmp/doc.md"], check=True)  # noqa: S108
        code, body, s = _curl(name, "-F", "file=@/tmp/doc.md;type=text/markdown", "http://127.0.0.1:8000/upload")
        out["upload"] = {"status": code, "seconds": s, "chunks": body.get("chunks")}
        q = json.dumps({"query": "how often are access rights reviewed?"})
        code, body, s = _curl(name, "-H", "Content-Type: application/json", "-d", q, "http://127.0.0.1:8000/search")
        out["search"] = {
            "status": code,
            "seconds": s,
            "mode": body.get("mode"),
            "results": len(body.get("results", [])),
        }
        code, body, s = _curl(
            name, "-H", "Content-Type: application/json", "-d", json.dumps(ANSWER), "http://127.0.0.1:8000/answer"
        )
        grade = body.get("grade", {})
        out["answer"] = {"status": code, "seconds": s, "method": grade.get("method"), "label": grade.get("label")}
        code, body, s = _curl(name, "-H", "Content-Type: application/json", "-d", q, "http://127.0.0.1:8000/search")
        out["second_search_seconds"] = s
        out["errors_logged"] = sum(
            "unavailable" in line.lower() or "error" in line.lower()
            for line in subprocess.run(["docker", "logs", name], capture_output=True, text=True).stderr.splitlines()
        )
        return out
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    report: dict = {"images": {}, "runs": {}}
    for target in ("app", "app-models"):
        report["images"][target] = build(target)
        print(target, report["images"][target], flush=True)
        for network in (True, False):
            key = f"{target}, {'network' if network else 'no network'}"
            report["runs"][key] = run(target, network)
            print(key, report["runs"][key], flush=True)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
