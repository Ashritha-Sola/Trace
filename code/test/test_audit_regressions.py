"""Regression tests for the 2026-12-06 engineering audit (ISS ids refer to docs/project/MASTER_CHECKLIST.md)."""

from __future__ import annotations

import csv
import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.challenge_adapter import load_challenge_folder
from backend.app.config import AppSettings, get_settings, load_threshold_config
from backend.app.eval_harness import evaluate_challenge_version
from backend.app.ingestion import normalize_raw_rows
from backend.app.replay import ReplayEngine
from backend.app.schemas import ReviewActionRequest
from backend.app.temporal import TemporalEngine

DATASETS = get_settings().data_dir / "datasets"

ROWS = [
    {"id": "DEF-1", "type": "defect", "day": 1, "text": "Clearing settlement batch defect", "severity": 2, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1-SECRET"},
    {"id": "CTF-2", "type": "control_failure", "day": 2, "text": "Clearing settlement reconciliation control failure", "severity": 3, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1-SECRET"},
    {"id": "INC-3", "type": "incident", "day": 3, "text": "Clearing settlement incident break", "severity": 4, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1-SECRET"},
    {"id": "KRI-4", "type": "kri", "day": 4, "text": "Clearing settlement failed KRI spike", "severity": 5, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1-SECRET"},
    {"id": "INC-5", "type": "incident", "day": 5, "text": "Clearing settlement incident repeat", "severity": 4, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1-SECRET"},
    {"id": "KRI-6", "type": "kri", "day": 6, "text": "Clearing settlement KRI breach", "severity": 4, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1-SECRET"},
]


def _settings(tmp_path: Path, data_dir: Path | None = None) -> AppSettings:
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    return AppSettings(data_dir=data_dir or tmp_path, state_dir=state, audit_log_path=state / "a.jsonl",
                       seeded_records_path=state / "r.jsonl", ground_truth_path=state / "g.json",
                       entities_path=state / "e.json", dataset_meta_path=state / "m.json")


@pytest.fixture()
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from backend.app import main

    settings = _settings(tmp_path)
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "engine", ReplayEngine(settings=settings, auto_load_store=False))
    client = TestClient(main.app)
    assert client.post("/api/seed", json={"records": ROWS}).status_code == 200
    return client, main, settings


def test_concurrent_steps_are_serialised(api) -> None:  # ISS-11
    client, main, _ = api
    errors: list[int] = []

    def step() -> None:
        r = client.post("/api/replay/step")
        if r.status_code != 200:
            errors.append(r.status_code)

    threads = [threading.Thread(target=step) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert main.engine.current_day == main.engine.max_day == 6
    assert sorted(main.engine.daily_insights) == [1, 2, 3, 4, 5, 6]
    assert client.get("/api/audit/verify").json()["valid"]


def test_reading_a_future_day_does_not_move_the_clock(api) -> None:  # ISS-12
    client, main, _ = api
    client.post("/api/replay/seek/2")
    assert client.get("/api/day/5").status_code == 409
    assert main.engine.current_day == 2
    assert client.get("/api/day/2").status_code == 200


def test_invalid_uploads_leave_active_dataset_untouched(api) -> None:  # ISS-13
    client, main, _ = api
    before = [r.id for r in main.engine.records]
    assert client.post("/api/seed/upload", files={"file": ("a.exe", b"MZ\x90\x00", "application/octet-stream")}).status_code == 415
    assert client.post("/api/seed/upload", files={"file": ("empty.csv", b"id,type,day,text\n", "text/csv")}).status_code == 422
    assert client.post("/api/seed/upload", files={"file": ("bad.json", b"{not json", "application/json")}).status_code == 422
    assert client.post("/api/seed", json={"records": []}).status_code == 422
    assert [r.id for r in main.engine.records] == before


def test_api_input_limits(api) -> None:  # ISS-13
    client, main, _ = api
    client.post("/api/replay/run-all")
    ins = next(i for d in main.engine.daily_insights.values() for i in d)
    assert client.post(f"/api/insights/{ins.id}/review", json={"decision": "escalated", "rationale": "x" * 2001}).status_code == 422
    assert client.post("/api/qa", json={"question": "q" * 1001}).status_code == 422


def test_audit_trail_survives_dataset_switch(api) -> None:  # ISS-02
    client, main, _ = api
    client.post("/api/replay/run-all")
    n_before = client.get("/api/audit/verify").json()["entries_checked"]
    assert client.post("/api/seed", json={"records": ROWS[:3]}).status_code == 200
    v = client.get("/api/audit/verify").json()
    assert v["valid"] and v["entries_checked"] > n_before


def test_reviews_and_clock_persist_across_restart(api) -> None:  # ISS-03
    client, main, settings = api
    client.post("/api/replay/seek/4")
    ins = main.engine.daily_insights[4][0]
    assert client.post(f"/api/insights/{ins.id}/review", json={"decision": "escalated", "rationale": "keep"}).status_code == 200
    restarted = ReplayEngine(settings=settings, auto_load_store=True)
    assert restarted.current_day == 4
    assert restarted.reviews and restarted.review_journal[-1]["decision"] == "escalated"
    # A different dataset does not inherit those reviews
    restarted.load_dataset(normalize_raw_rows(ROWS[:3]), persist=False, log_seed=False)
    assert restarted.reviews == {}


def test_scenario_labels_never_reach_runtime_outputs(api) -> None:  # ISS-09
    client, main, _ = api
    client.post("/api/replay/run-all")
    payloads = [client.get(p).text for p in ("/api/state", "/api/day/6", "/api/insights", "/api/records")]
    payloads.append(json.dumps([r.model_dump() for r in main.engine.records]))
    for text in payloads:
        assert "S1-SECRET" not in text and "scenario_id" not in text


def test_routine_pass_does_not_contradict_but_targeted_retest_does() -> None:  # ISS-05
    eng = ReplayEngine(settings=None, auto_load_store=False)
    rows = [
        {"id": "PASS-0", "type": "control_test", "day": 1, "text": "Routine control test passed", "severity": 1, "app": "APP-X", "control": "CTL-9", "status": "passed"},
        {"id": "F-1", "type": "control_failure", "day": 2, "text": "Control failure on retry handling", "severity": 3, "app": "APP-X", "control": "CTL-9"},
        {"id": "F-2", "type": "incident", "day": 3, "text": "Incident on retry handling", "severity": 4, "app": "APP-X", "control": "CTL-9"},
        {"id": "PASS-4", "type": "control_test", "day": 4, "text": "Targeted re-test passed", "severity": 1, "app": "APP-X", "control": "CTL-9", "status": "passed"},
    ]
    recs = normalize_raw_rows(rows)
    eng.load_dataset(recs, persist=False, log_seed=False)
    by_id = {r.id: r for r in recs}
    routine = [by_id[i] for i in ("PASS-0", "F-1", "F-2")]
    reasons, _, notes = TemporalEngine._detect_contradictions(routine, eng.kg)
    assert reasons == [] and notes  # prior state is context, not a contradiction
    reasons, ratio, _ = TemporalEngine._detect_contradictions(routine + [by_id["PASS-4"]], eng.kg)
    assert reasons and ratio > 0


def test_records_are_released_on_observed_day_and_baseline_is_causal() -> None:  # ISS-04 / ISS-08
    recs, _, meta = load_challenge_folder(DATASETS / "main")
    B = meta["baseline_days"]
    delayed = 0
    for r in recs:
        obs = (r.extra or {}).get("observed_day") if hasattr(r, "extra") else None
        ev = (r.extra or {}).get("event_day") if hasattr(r, "extra") else None
        if obs is not None:
            assert r.day >= obs and (ev is None or r.day >= ev)
            delayed += int(r.day > (ev or r.day))
        if r.id.startswith(("TELKRI", "AUTHKRI", "SECBURST", "IMPBURST")):
            assert r.day > B, r.id  # statistical signals only after the causal warm-up
    assert delayed > 0  # late-arriving evidence exists and is honoured


def test_every_catalogue_relationship_is_a_graph_edge() -> None:  # ISS-07
    recs, ents, _ = load_challenge_folder(DATASETS / "main")
    eng = ReplayEngine(settings=None, auto_load_store=False)
    eng.load_dataset(recs, entities=ents, persist=False, log_seed=False)
    g = eng.kg.graph
    with (DATASETS / "main" / "relationships.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    cols = list(rows[0])
    missing = [(r[cols[0]], r[cols[1]]) for r in rows if not (g.has_edge(r[cols[0]], r[cols[1]]) or g.has_edge(r[cols[1]], r[cols[0]]))]
    assert not missing


@pytest.mark.parametrize("ver", ["main", "reseed", "shifted", "null", "hard"])
def test_official_versions_pass_with_bounded_false_ambiguity(ver: str) -> None:  # ISS-06 / ISS-10
    gt = json.loads((DATASETS / "_eval_only" / f"{ver}_eval.json").read_text(encoding="utf-8"))
    res = evaluate_challenge_version(DATASETS / ver, gt, load_threshold_config())
    assert res["pass"], res["note"]
    assert res["false_alerts"] == 0
    assert res["off_target_ambiguous"] <= 15  # was 64-103 before the concern gate


def test_eval_endpoint_scores_challenge_folder_from_eval_only_labels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # ISS-10
    from backend.app import main

    settings = _settings(tmp_path, data_dir=get_settings().data_dir)
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "engine", ReplayEngine(settings=settings, auto_load_store=False))
    c = TestClient(main.app)
    ids = [d["id"] for d in c.get("/api/datasets").json()["datasets"] if d["id"].endswith("main")]
    assert ids
    assert c.post("/api/datasets/select", json={"dataset_id": ids[0]}).status_code == 200
    assert main.engine.ground_truth == []  # labels are not loaded into the runtime engine
    res = c.get("/api/eval").json()
    assert res["total_scenarios"] == 1 and res["passed"] == 1 and res["false_alerts"] == 0


def test_change_and_business_events_surface_as_causal_alternative_explanations() -> None:  # ISS-17
    recs, ents, _ = load_challenge_folder(DATASETS / "main")
    events = [ev for e in ents for ev in e.extra.get("context_events", [])]
    assert events and {ev["kind"] for ev in events} == {"change", "business_event"}
    eng = ReplayEngine(settings=None, auto_load_store=False)
    eng.load_dataset(recs, entities=ents, persist=False, log_seed=False)
    eng.run_all(log_audit=False)
    by_id = {ev["id"]: ev for ev in events}
    seen = 0
    for day, insights in eng.daily_insights.items():
        for ins in insights:
            for note in ins.counter_evidence:
                if note.startswith("Alternative explanation: "):
                    seen += 1
                    ev_id = note.split()[2]
                    assert by_id[ev_id]["day"] <= day  # never cites an event not yet observed
    assert seen > 0


def test_failure_mode_taxonomy_is_configurable() -> None:  # ISS-20
    from backend.app.semantics import DEFAULT_FAILURE_MODES, load_failure_modes

    assert load_failure_modes() == DEFAULT_FAILURE_MODES  # shipped config mirrors the fallback exactly
