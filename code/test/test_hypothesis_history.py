"""Regression tests: per-hypothesis history from stored snapshots — identity, no leakage, no recomputation."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import AppSettings
from backend.app.ingestion import normalize_raw_rows
from backend.app.replay import ReplayEngine
from backend.app.schemas import ConfidenceBreakdown, Insight

_TRUE = {"app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON", "bu": "BU-OPS"}
ROWS = [
    {"id": "DEF-7", "type": "defect", "day": 1, "text": "Payment reconciliation rounding defect in settlement job", "severity": 2, **_TRUE},
    {"id": "CTL-3", "type": "control_failure", "day": 3, "text": "Daily payment reconciliation control check failed on ledger mismatch", "severity": 3, **_TRUE},
    {"id": "INC-104", "type": "incident", "day": 4, "text": "Payment settlement incident caused reconciliation break across clearing", "severity": 4, **_TRUE},
    {"id": "KRI-22", "type": "kri", "day": 5, "text": "Failed payment reconciliation transactions KRI elevated above threshold", "severity": 5, **_TRUE},
    {"id": "NOI-1", "type": "issue", "day": 1, "text": "Payment reconciliation timeout alert during archive report", "severity": 2, "app": "APP-HR", "control": "CTL-91"},
    {"id": "NOI-2", "type": "defect", "day": 2, "text": "Payment reconciliation timeout alert during tax export", "severity": 2, "app": "APP-TAX", "control": "CTL-92"},
    {"id": "LATE-1", "type": "issue", "day": 6, "text": "Unrelated card token cache warning", "severity": 1, "app": "APP-TOK"},
]
CID = "CLU-APP-PAY"


def _engine(tmp_path: Path) -> ReplayEngine:
    settings = AppSettings(
        state_dir=tmp_path,
        data_dir=tmp_path,
        audit_log_path=tmp_path / "audit.jsonl",
        seeded_records_path=tmp_path / "records.jsonl",
        ground_truth_path=tmp_path / "gt.json",
    )
    eng = ReplayEngine(settings=settings, auto_load_store=False)
    eng.load_dataset(normalize_raw_rows(ROWS), clear_existing=True, persist=False, log_seed=False)
    return eng


def test_history_matches_daily_snapshots_and_identity(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)
    hist = eng.get_hypothesis_history(CID)
    assert hist is not None and hist["identity_basis"] == "anchor_entity"
    assert hist["first_emerging_day"] is not None

    for p in hist["points"]:
        snaps = [i for i in eng.daily_insights[p["day"]] if i.cluster_id == CID]
        assert len(snaps) == 1
        snap = snaps[0]
        assert p["insight_id"] == snap.id == f"INS-D{p['day']}-{CID}"
        assert (p["status"], p["confidence"], p["evidence"]) == (snap.status, snap.confidence, snap.evidence)
        # Evidence deltas are consistent with the evidence sets
        assert set(p["evidence_added"]) <= set(p["evidence"])
        if p["score_model"] == "weighted":
            recon = sum(p["contributions"].values()) - sum(p["penalties"].values())
            assert abs(max(0.0, min(1.0, recon)) - p["confidence"]) <= 0.01

    # Every day the hypothesis exists is represented, in order, and the emerging day is marked
    present = [d for d, ins in sorted(eng.daily_insights.items()) if any(i.cluster_id == CID for i in ins)]
    assert [p["day"] for p in hist["points"]] == present
    assert any(c["to"] == "emerging" for c in hist["status_changes"]) or hist["points"][0]["status"] == "emerging"


def test_history_never_includes_future_assessments(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.seek_day(4, log_audit=False)
    live = eng.get_hypothesis_history(CID)
    assert live is not None and live["horizon_day"] == 4

    eng.run_all(log_audit=False)
    hist4 = eng.get_hypothesis_history(CID, day=4)
    assert hist4 == live  # identical to what was known when the clock was really at Day 4
    assert all(p["day"] <= 4 for p in hist4["points"])
    assert eng.get_hypothesis_history(CID, day=99)["horizon_day"] == eng.current_day


def test_history_reads_snapshots_without_recomputation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)

    def _boom(*_a, **_k):
        raise AssertionError("history must not recompute the replay")

    monkeypatch.setattr(eng, "step_day", _boom)
    monkeypatch.setattr(eng, "reset_clock", _boom)
    monkeypatch.setattr(eng.temporal, "evaluate_day", _boom)
    assert eng.get_hypothesis_history(CID, day=3) is not None


def _ins(day: int, cid: str, evidence: list[str], conf: float = 0.5, status: str = "ambiguous") -> Insight:
    return Insight(
        id=f"INS-D{day}-{cid}", status=status, risk="r", day=day, cluster_id=cid, confidence=conf,
        confidence_breakdown=ConfidenceBreakdown(), evidence=evidence, evidence_count=len(evidence),
    )


def test_continuity_recurrence_duplicates_and_positional_ids(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.current_day = 6
    days = {
        1: [_ins(1, "NOVEL-1", ["A", "B"])],
        2: [_ins(2, "NOVEL-1", ["B", "C"])],                      # continuous (shares B)
        3: [_ins(3, "NOVEL-1", ["X", "Y"])],                      # positional id reused for a different pattern
        5: [_ins(5, "NOVEL-1", ["Y", "Z"], conf=0.3),             # recurrence after gap; duplicate same day:
            _ins(5, "NOVEL-1", ["Q"], conf=0.9)],                 # follows evidence continuity, not max confidence
        6: [_ins(6, "NOVEL-1", ["Z"], status="emerging", conf=0.7)],
    }
    eng.daily_insights = {}
    for d, ins in days.items():
        eng._assign_identity(d, ins)
        eng.daily_insights[d] = ins
    h = eng.get_hypothesis_history("NOVEL-1")
    assert h["identity_basis"] == "positional"
    assert [p["continuity"] for p in h["points"]] == ["first", "continuous", "evidence_break", "recurrence", "continuous"]
    d5 = h["points"][3]
    assert d5["evidence"] == ["Y", "Z"] and d5["same_day_instances"] == 2 and len(d5["alternate_insight_ids"]) == 1
    assert h["episodes"] == [{"start_day": 1, "end_day": 2}, {"start_day": 3, "end_day": 3}, {"start_day": 5, "end_day": 6}]
    assert h["first_emerging_day"] == 6 and h["latest_status"] == "emerging"
    assert h["points"][1]["evidence_added"] == ["C"] and h["points"][1]["evidence_dropped"] == ["A"]


def test_api_hypothesis_history_endpoint(tmp_path: Path) -> None:
    from backend.app import main

    original = main.engine
    main.engine = _engine(tmp_path)
    try:
        client = TestClient(main.app)
        assert client.get(f"/api/hypotheses/{CID}/history").status_code == 404  # nothing replayed yet
        assert client.post("/api/replay/run-all").status_code == 200
        res = client.get(f"/api/hypotheses/{CID}/history", params={"day": 3})
        assert res.status_code == 200
        body = res.json()
        assert body["horizon_day"] == 3 and all(p["day"] <= 3 for p in body["points"])
        assert body["thresholds"]["emerging"] is not None and body["weights"]
        assert client.get("/api/hypotheses/CLU-DOES-NOT-EXIST/history").status_code == 404
    finally:
        main.engine = original
