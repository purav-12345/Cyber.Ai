"""Feature 36: the grader model registry (MLflow), with ``champion`` and ``challenger`` aliases.

    python -m cyberai_eval.registry register cyberai-grader --repo R --file F --revision SHA --run RUN_ID
    python -m cyberai_eval.registry alias cyberai-grader challenger 3
    python -m cyberai_eval.registry promote cyberai-grader          # challenger becomes champion
    python -m cyberai_eval.registry show cyberai-grader
    python -m cyberai_eval.registry env cyberai-grader              # the API settings for both, to deploy

A version is a pointer to a GGUF file (pinned revision, feature 32) plus the run
that evaluated it; the API keeps reading plain settings, which ``env`` prints.
"""

from __future__ import annotations

import argparse
import json

from cyberai_eval import tracking


def _client():
    mlflow = tracking._mlflow()
    if mlflow is None:
        raise SystemExit("MLflow is required: pip install -r requirements-tracking.txt")
    return mlflow.MlflowClient()


def register(name: str, repo: str, file: str, revision: str, run_id: str | None, path: str = "") -> str:
    c = _client()
    try:
        c.get_registered_model(name)
    except Exception:
        c.create_registered_model(name, description="GGUF answer graders served by the API (feature 36)")
    source = path or f"hf://{repo}/{file}@{revision}"
    tags = {"repo": repo, "file": file, "revision": revision, "path": path}
    v = c.create_model_version(name, source=source, run_id=run_id, tags={k: x for k, x in tags.items() if x})
    return v.version


def set_alias(name: str, alias: str, version: str) -> None:
    _client().set_registered_model_alias(name, alias, version)


def promote(name: str) -> str:
    """The challenger becomes the champion; the old champion is kept as ``previous`` for a rollback."""
    c = _client()
    challenger = c.get_model_version_by_alias(name, "challenger")
    try:
        c.set_registered_model_alias(name, "previous", c.get_model_version_by_alias(name, "champion").version)
    except Exception:  # no champion yet
        pass
    c.set_registered_model_alias(name, "champion", challenger.version)
    c.delete_registered_model_alias(name, "challenger")
    return challenger.version


def describe(name: str) -> dict:
    c = _client()
    out = {}
    for alias in ("champion", "challenger", "previous"):
        try:
            v = c.get_model_version_by_alias(name, alias)
        except Exception:
            continue
        out[alias] = {"version": v.version, "run_id": v.run_id, **v.tags}
    return out


def env(name: str) -> dict[str, str]:
    """API settings that serve the champion and shadow-grade the challenger."""
    d = describe(name)
    out: dict[str, str] = {}
    for alias, prefix in (("champion", "GRADER_MODEL"), ("challenger", "SHADOW_GRADER_MODEL")):
        v = d.get(alias)
        if not v:
            continue
        if v.get("path"):
            out[f"{prefix}_PATH"] = v["path"]
        else:
            out[f"{prefix}_FILE"] = v["file"]
            if prefix == "GRADER_MODEL":
                out["GRADER_MODEL_REPO"] = v["repo"]
                out["GRADER_MODEL_REVISION"] = v["revision"]
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register")
    r.add_argument("name")
    r.add_argument("--repo", default="")
    r.add_argument("--file", default="")
    r.add_argument("--revision", default="")
    r.add_argument("--path", default="")
    r.add_argument("--run")
    a = sub.add_parser("alias")
    a.add_argument("name")
    a.add_argument("alias", choices=("champion", "challenger", "previous"))
    a.add_argument("version")
    for cmd in ("promote", "show", "env"):
        sub.add_parser(cmd).add_argument("name")
    args = p.parse_args()
    if args.cmd == "register":
        print(register(args.name, args.repo, args.file, args.revision, args.run, args.path))
    elif args.cmd == "alias":
        set_alias(args.name, args.alias, args.version)
    elif args.cmd == "promote":
        print(promote(args.name))
    elif args.cmd == "show":
        print(json.dumps(describe(args.name), indent=2))
    else:
        print("\n".join(f"{k}={v}" for k, v in env(args.name).items()))


if __name__ == "__main__":
    main()
