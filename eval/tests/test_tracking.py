"""Feature 36: experiment tracking and the grader registry (skipped without MLflow)."""

from __future__ import annotations

import pytest

from cyberai_eval import tracking


def test_reports_flatten_to_metric_names():
    report = {"grader-llm": {"answer_grading_heldout": {"label_accuracy": 0.86, "ok": True, "per": {"<0.6": 3}}}}
    assert tracking.flatten(report) == {
        "grader-llm.answer_grading_heldout.label_accuracy": 0.86,
        "grader-llm.answer_grading_heldout.per._0.6": 3.0,
    }


def test_tracking_is_off_without_a_store(monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    with tracking.run("x", {"a": 1}) as active:
        assert active is None


@pytest.fixture
def store(monkeypatch, tmp_path):
    pytest.importorskip("mlflow")
    pytest.importorskip("alembic")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlruns.db'}")
    monkeypatch.chdir(tmp_path)  # artifacts of the default experiment go under the working directory
    return tmp_path


def test_an_evaluation_is_tracked_with_its_lineage(store, tmp_path):
    import mlflow

    out = tmp_path / "r.json"
    out.write_text("{}")
    with tracking.run("eval ci", {"split": "ci", **tracking.grader_params()}, {"kind": "evaluation"}) as active:
        tracking.log_report({"systems": {"bm25": {"retrieval": {"mrr": 0.8}}}}, [out])
    run = mlflow.get_run(active.info.run_id)
    assert run.data.metrics == {"bm25.retrieval.mrr": 0.8}
    assert run.data.params["split"] == "ci" and run.data.params["grader_revision"]
    assert run.data.tags["kind"] == "evaluation" and run.data.tags["git_sha"]


def test_registry_promotes_the_challenger_and_prints_the_settings(store):
    from cyberai_eval import registry

    v1 = registry.register("g", "Qwen/R", "q4.gguf", "abc", None)
    v2 = registry.register("g", "", "", "", None, path="/models/student.gguf")
    registry.set_alias("g", "champion", v1)
    registry.set_alias("g", "challenger", v2)
    assert registry.env("g") == {
        "GRADER_MODEL_FILE": "q4.gguf",
        "GRADER_MODEL_REPO": "Qwen/R",
        "GRADER_MODEL_REVISION": "abc",
        "SHADOW_GRADER_MODEL_PATH": "/models/student.gguf",
    }
    assert registry.promote("g") == v2
    d = registry.describe("g")
    assert d["champion"]["version"] == v2 and d["previous"]["version"] == v1 and "challenger" not in d
    assert registry.env("g") == {"GRADER_MODEL_PATH": "/models/student.gguf"}
