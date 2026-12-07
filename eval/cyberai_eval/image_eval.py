"""Feature 32: the image with the models baked in, against the plain image.

Both images are built with the local LLM grader (``INSTALL_LLM=1``). Each is
started four ways: with network and without (``--network none``), and for each
the first requests are timed: an upload, a hybrid search with reranking, and
grading an answer. Requests run inside the container with curl, so the
no-network case needs no published port. A request "works" when it returns 200
and, for grading, when the local model produced the grade rather than the rules.

    python -m cyberai_eval.image_eval --out reports/image.json

Behind a TLS-intercepting proxy, ``--ca-cert`` and ``--proxy`` build from a
temporary copy of the build context whose first layer trusts that CA, and run the
networked containers on the host network through the proxy. The committed
Dockerfile is not changed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = (
    "Access control policy.\n\nAll staff use multi-factor authentication for email, VPN and cloud consoles. "
    "Access rights are reviewed every quarter by the system owners and removed within one day of leaving.\n\n"
    "Backups run nightly and a restore is tested every quarter.\n"
)
# A held-out answer the rules are not confident about (0.55 < 0.7), so the cascade asks the local model.
ANSWER = {
    "question": "Is multi-factor authentication required for remote and privileged access?",
    "answer": "VPN needs a code from the authenticator app. Our domain admins still log in on-prem with just a password though.",
}


def _sh(*cmd: str, check: bool = True) -> str:
    return subprocess.run(cmd, check=check, capture_output=True, text=True).stdout.strip()


CA_LAYER = """COPY extra-ca.crt /tmp/extra-ca.crt
RUN cat /tmp/extra-ca.crt >> /etc/ssl/certs/ca-certificates.crt
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \\
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt
"""


def _context(ca: Path | None) -> Path:
    if ca is None:
        return ROOT / "api"
    ctx = Path(tempfile.mkdtemp(prefix="img-ctx-")) / "api"
    shutil.copytree(ROOT / "api", ctx, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "data"))
    shutil.copy(ca, ctx / "extra-ca.crt")
    dockerfile = (ctx / "Dockerfile").read_text()
    first = "FROM python:3.11-slim AS app\n"
    assert first in dockerfile
    (ctx / "Dockerfile").write_text(dockerfile.replace(first, first + CA_LAYER, 1))
    return ctx


def build(target: str, ca: Path | None = None, proxy: str = "") -> dict:
    t = time.perf_counter()
    cmd = ["docker", "build", "--target", target, "--build-arg", "INSTALL_LLM=1", "-t", f"cyberai:{target}"]
    if proxy:
        cmd += ["--network", "host"]
        for k in ("HTTPS_PROXY", "https_proxy"):
            cmd += ["--build-arg", f"{k}={proxy}"]
        cmd += ["--build-arg", f"NO_PROXY={os.environ.get('NO_PROXY', '')}"]
    subprocess.run([*cmd, str(_context(ca))], check=True, stdout=subprocess.DEVNULL)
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


def run(target: str, network: bool, proxy: str = "") -> dict:
    name = f"img-eval-{target}-{'net' if network else 'offline'}"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    cmd = ["docker", "run", "-d", "--name", name, "-e", "AUTH_DISABLED=1", "-e", "ENABLE_LLM=0"]
    cmd += ["-e", "RATE_LIMIT_PER_MINUTE=100000"]
    if not network:
        cmd += ["--network", "none"]
    elif proxy:  # the proxy listens on the host's loopback
        cmd += ["--network", "host", "-e", f"HTTPS_PROXY={proxy}", "-e", f"NO_PROXY={os.environ.get('NO_PROXY', '')}"]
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
    p.add_argument("--ca-cert", type=Path, help="CA of a TLS-intercepting proxy, trusted in a first layer")
    p.add_argument("--proxy", default="", help="HTTPS proxy for the build and the networked containers")
    p.add_argument("--skip-build", type=Path, help="reuse the images and build results of this earlier report")
    a = p.parse_args()
    report: dict = {"images": {}, "runs": {}}
    for target in ("app", "app-models"):
        if a.skip_build:
            report["images"][target] = json.loads(a.skip_build.read_text())["images"][target]
        else:
            report["images"][target] = build(target, a.ca_cert, a.proxy)
        print(target, report["images"][target], flush=True)
        for network in (True, False):
            key = f"{target}, {'network' if network else 'no network'}"
            report["runs"][key] = run(target, network, a.proxy)
            print(key, report["runs"][key], flush=True)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
