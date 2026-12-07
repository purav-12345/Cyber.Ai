"""Vercel build step: copy the API package into this folder so the function bundles it."""

import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent.parent / "api" / "app"

if __name__ == "__main__":
    target = HERE / "app"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(SOURCE, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    print(f"copied {sum(1 for _ in target.rglob('*'))} files from {SOURCE}")
