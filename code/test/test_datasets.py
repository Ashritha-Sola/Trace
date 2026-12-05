"""Regression + API tests: dynamic dataset discovery/selection, isolation, invalid input, no label leakage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.challenge_adapter import CHALLENGE_CORE_FILES
from backend.app.config import AppSettings
from backend.app.datasets import discover_datasets
from backend.app.ingestion import normalize_ground_truth, normalize_raw_rows
from backend.app.replay import ReplayEngine
from backend.app.schemas import ReviewActionRequest

from test_hypothesis_history import ROWS  # shared fixture rows (tests/ is on sys.path under pytest)

GT = [{"scenario_id": "SCN-PAY", "expected_risk": "SECRET-LABEL-payment reconciliation", "expected_status": "emerging",
       "required_evidence": ["DEF-7", "KRI-22"], "earliest_day": 3, "latest_day": 6}]
ROWS_B = [{"id": f"B-{d}", "type": "incident", "day": d, "text": f"Wallet token outage {d}", "severity": 3, "app": "APP-WAL"}
          for d in (1, 2, 3)]


def _make_data_dir(root: Path) -> Path:
    data = root / "data"
    ds = data / "datasets"
    (ds / "alpha").mkdir(parents=True)
    for f in CHALLENGE_CORE_FILES | {"controls.csv"}:
        (ds / "alpha" / f).write_text("id\n1\n")
    (ds / "partial").mkdir()
    (ds / "partial" / "services.csv").write_text("id\n1\n")
    (ds / "emptydir").mkdir()
    (ds / "_eval_only").mkdir()
    (ds / "_eval_only" / "alpha_eval.json").write_text(json.dumps({"intended_scenario": "SECRET-LABEL"}))
    (data / "with_labels.json").write_text(json.dumps({"records": ROWS, "ground_truth": GT}))
    (data / "plain_b.json").write_text(json.dumps({"records": ROWS_B}))
    (data / "corrupt.json").write_text("{not json")
    (data / "empty.csv").write_text("")
    (data / "notes.md").write_text("not a dataset")
    (data / ".hidden.json").write_text("[]")
    return data


def test_discovery_is_dynamic_and_reports_metadata_without_labels(tmp_path: Path) -> None:
    data = _make_data_dir(tmp_path)
    items = {d["id"]: d for d in discover_datasets(data)}
    assert set(items) == {"datasets/alpha", "datasets/partial", "datasets/emptydir",
                          "with_labels.json", "plain_b.json", "corrupt.json", "empty.csv"}
    a = items["datasets/alpha"]
    assert (a["kind"], a["compatible"], a["evaluation_labels_available"], a["file_count"]) == ("challenge_folder", True, True, 5)
    assert items["datasets/partial"]["compatible"] is False and "missing" in items["datasets/partial"]["issues"][0]
    assert items["datasets/emptydir"]["compatible"] is False
    assert items["empty.csv"]["issues"] == ["Empty file."]
    assert items["with_labels.json"]["evaluation_labels_available"] is True
    assert items["plain_b.json"]["evaluation_labels_available"] is False
    # Metadata only: no label contents, no absolute paths
    blob = json.dumps(list(items.values()))
    assert "SECRET-LABEL" not in blob and str(tmp_path) not in blob
    # Newly added datasets appear without code changes
    (data / "datasets" / "beta").mkdir()
    for f in CHALLENGE_CORE_FILES:
        (data / "datasets" / "beta" / f).write_text("id\n1\n")
    assert "datasets/beta" in {d["id"] for d in discover_datasets(data)}
    assert discover_datasets(tmp_path / "missing") == []


def test_repository_datasets_are_discovered(tmp_path: Path) -> None:
    repo_data = Path(__file__).resolve().parents[1] / "src" / "data"
    if not (repo_data / "datasets").is_dir():
        pytest.skip("repository data folder not present")
    found = {d["id"]: d for d in discover_datasets(repo_data)}
    expected = {f"datasets/{p.name}" for p in (repo_data / "datasets").iterdir() if p.is_dir() and not p.name.startswith("_")}
    assert expected <= set(found) and not any("_eval_only" in i for i in found)
    assert all(found[i]["kind"] == "challenge_folder" and found[i]["compatible"] for i in expected)


def test_ground_truth_does_not_influence_runtime_analysis(tmp_path: Path) -> None:
    def run(gt, rows) -> list[dict]:
        (tmp_path / str(len(rows)) / str(bool(gt))).mkdir(parents=True, exist_ok=True)
        d = tmp_path / str(len(rows)) / str(bool(gt))
        eng = ReplayEngine(settings=AppSettings(state_dir=d, data_dir=d, audit_log_path=d / "a.jsonl",
                                                seeded_records_path=d / "r.jsonl", ground_truth_path=d / "g.json"),
                           auto_load_store=False)
        eng.load_dataset(normalize_raw_rows(rows), normalize_ground_truth(gt), persist=False, log_seed=False)
        eng.run_all(log_audit=False)
        return [i.model_dump(exclude={"narrative"}) for ins in eng.daily_insights.values() for i in ins]

    assert run(GT, ROWS) == run([], ROWS)


def test_api_list_select_isolation_and_invalid_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app import main

    data = _make_data_dir(tmp_path)
    state = tmp_path / "state"
    state.mkdir()
    settings = AppSettings(data_dir=data, state_dir=state, audit_log_path=state / "a.jsonl",
                           seeded_records_path=state / "r.jsonl", ground_truth_path=state / "g.json",
                           entities_path=state / "e.json", dataset_meta_path=state / "m.json")
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "engine", ReplayEngine(settings=settings, auto_load_store=False))
    c = TestClient(main.app)

    listing = c.get("/api/datasets").json()
    assert "SECRET-LABEL" not in json.dumps(listing)
    assert not any(d["active"] for d in listing["datasets"])

    # Invalid / missing / unsafe selections fail cleanly and change nothing
    assert c.post("/api/datasets/select", json={"dataset_id": "nope.json"}).status_code == 404
    assert c.post("/api/datasets/select", json={"dataset_id": "../state/r.jsonl"}).status_code == 404
    assert c.post("/api/datasets/select", json={"dataset_id": "datasets/_eval_only"}).status_code == 404
    assert c.post("/api/datasets/select", json={"dataset_id": "datasets/partial"}).status_code == 422
    assert c.post("/api/datasets/select", json={"dataset_id": "empty.csv"}).status_code == 422

    r = c.post("/api/datasets/select", json={"dataset_id": "with_labels.json", "run_all": True})
    assert r.status_code == 200 and r.json()["records_loaded"] == len(ROWS) and r.json()["current_day"] == 6
    eng = main.engine
    ins = eng.daily_insights[4][0]
    eng.record_review_action(ins.id, ReviewActionRequest(decision="escalated"))
    assert eng.reviews and eng.ground_truth

    # Corrupt dataset: 422, active dataset and its state untouched
    assert c.post("/api/datasets/select", json={"dataset_id": "corrupt.json"}).status_code == 422
    assert eng.dataset_name == "with_labels.json" and len(eng.records) == len(ROWS) and eng.reviews

    listing = c.get("/api/datasets").json()
    active = [d for d in listing["datasets"] if d["active"]]
    assert [d["id"] for d in active] == ["with_labels.json"] and active[0]["last_loaded"]["records_loaded"] == len(ROWS)

    # Switching isolates: nothing from the previous dataset survives
    r = c.post("/api/datasets/select", json={"dataset_id": "plain_b.json"})
    assert r.status_code == 200 and r.json()["current_day"] == 0
    assert {x.id for x in eng.records} == {x["id"] for x in ROWS_B}
    assert eng.reviews == {} and eng.review_journal == [] and eng.ground_truth == [] and eng.daily_insights == {}
    assert c.get("/api/state").json()["dataset_name"] == "plain_b.json"
    assert c.get("/api/records", params={"search": "Payment"}).json()["total"] == 0
