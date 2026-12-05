"""Dynamic dataset generation, held-out evaluation and the baseline/ablation comparison."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import AppSettings, get_settings, load_threshold_config
from backend.app.eval_harness import compare_methods, evaluate_challenge_version, labelled_versions
from backend.app.replay import ReplayEngine

DATA = get_settings().data_dir
HOLDOUT = DATA / "holdout"


@pytest.fixture()
def gen_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from backend.app import main

    state = tmp_path / "state"
    state.mkdir()
    settings = AppSettings(data_dir=tmp_path / "data", state_dir=state, audit_log_path=state / "a.jsonl",
                           seeded_records_path=state / "r.jsonl", ground_truth_path=state / "g.json",
                           entities_path=state / "e.json", dataset_meta_path=state / "m.json")
    settings.data_dir.mkdir()
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "engine", ReplayEngine(settings=settings, auto_load_store=False))
    return TestClient(main.app), main, settings


def test_generate_dataset_endpoint_is_discoverable_reproducible_and_label_isolated(gen_api) -> None:
    client, main, settings = gen_api
    r = client.post("/api/datasets/generate", json={"seed": 424242, "scenario": "risk"})
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["qa_pass"] and info["risk_present"] and info["signal_records"] > 0 and info["days"] > 0
    assert "folder" not in info  # server paths are not exposed

    # Discovered like any other dataset, with labels detected but kept outside the dataset folder
    listing = {d["id"]: d for d in client.get("/api/datasets").json()["datasets"]}
    entry = listing[info["dataset_id"]]
    assert entry["kind"] == "challenge_folder" and entry["evaluation_labels_available"]
    vdir = settings.data_dir / "generated" / info["name"]
    assert not any("eval" in p.name for p in vdir.iterdir())

    # Downloads exist and are served; unsafe names are rejected
    assert client.get(info["downloads"]["zip"]).status_code == 200
    csv_text = client.get(info["downloads"]["csv"]).text
    assert csv_text.splitlines()[0].startswith("id,type,ts,day")
    assert client.get("/api/datasets/generated/..%2F..%2Fsecret/download").status_code != 200
    assert client.get("/api/datasets/generated/bad%20name!/download").status_code == 400

    # Same seed -> same scenario parameters and same data volume
    again = client.post("/api/datasets/generate", json={"seed": 424242, "scenario": "risk"}).json()
    for k in ("risk_service", "risk_start_day", "signal_strength", "decoy_count", "drop_domains", "raw_rows", "signal_records"):
        assert again[k] == info[k], k

    # The generated dataset loads and replays through the normal path
    assert client.post("/api/datasets/select", json={"dataset_id": info["dataset_id"], "run_all": True}).status_code == 200
    assert main.engine.ground_truth == []


@pytest.mark.parametrize("ver", sorted(p.name for p in HOLDOUT.iterdir() if not p.name.startswith("_")) if HOLDOUT.exists() else [])
def test_held_out_versions_pass_with_frozen_thresholds(ver: str) -> None:
    gt = json.loads((HOLDOUT / "_eval_only" / f"{ver}_eval.json").read_text(encoding="utf-8"))
    res = evaluate_challenge_version(HOLDOUT / ver, gt, load_threshold_config())
    assert res["pass"], res["note"]
    assert res["false_alerts"] == 0


def test_labelled_versions_are_discovered_without_a_fixed_list() -> None:
    names = {name for name, _, _ in labelled_versions(DATA)}
    assert {"datasets/main", "datasets/null"} <= names
    assert any(n.startswith("holdout/") for n in names)


def test_compare_methods_reports_baselines_full_model_and_ablations() -> None:
    versions = [v for v in labelled_versions(DATA) if v[0] == "holdout/holdout_null"]
    res = compare_methods(versions, load_threshold_config())
    kinds = {m["kind"] for m in res["methods"]}
    assert kinds == {"baseline", "model", "ablation"}
    full = next(m for m in res["methods"] if m["id"] == "full")
    assert full["total"] == 1 and full["passed"] == 1 and full["false_alert_days"] == 0
    # Every method is scored on the same versions
    assert all(len(m["results"]) == len(res["versions"]) for m in res["methods"])
