"""Tests for Citation Guard and Evaluation Harness."""

from __future__ import annotations

from pathlib import Path

from backend.app.eval_harness import evaluate_engine, tune_thresholds
from backend.app.ingestion import normalize_ground_truth, normalize_raw_rows
from backend.app.narrator import GroundedNarrator


def test_citation_guard_rejects_hallucinated_ids() -> None:
    allowed = {"DEF-7", "INC-104", "APP-PAY"}
    fallback = "Verified fallback citing [DEF-7, INC-104] on [APP-PAY]."

    ok_res = GroundedNarrator.verify_citations(
        "Defect DEF-7 and incident INC-104 impacted APP-PAY.",
        allowed,
        fallback=fallback,
    )
    assert ok_res.verified is True
    assert ok_res.rejected_ids == []

    bad_res = GroundedNarrator.verify_citations(
        "Incident INC-999 caused outage on APP-PAY.",
        allowed,
        fallback=fallback,
    )
    assert bad_res.verified is False
    assert "INC-999" in bad_res.rejected_ids
    assert bad_res.narrative == fallback


def test_evaluation_harness_and_tuner(tmp_path: Path) -> None:
    rows = [
        {"id": "R1", "type": "defect", "day": 1, "text": "Payment queue lag", "severity": 2, "app": "APP-PAY", "control": "CTL-1", "scenario_id": "S-EM"},
        {"id": "R2", "type": "control_failure", "day": 3, "text": "Payment control lag failure", "severity": 3, "app": "APP-PAY", "control": "CTL-1", "scenario_id": "S-EM"},
        {"id": "R3", "type": "incident", "day": 4, "text": "Payment queue outage incident", "severity": 4, "app": "APP-PAY", "control": "CTL-1", "scenario_id": "S-EM"},
        {"id": "R4", "type": "kri", "day": 5, "text": "Payment queue KRI breach", "severity": 5, "app": "APP-PAY", "control": "CTL-1", "scenario_id": "S-EM"},
        {"id": "N1", "type": "issue", "day": 2, "text": "Queue lag on print service", "severity": 2, "app": "APP-PRINT", "control": "CTL-9", "scenario_id": "S-NOISE"},
        {"id": "N2", "type": "defect", "day": 4, "text": "Queue lag on email service", "severity": 2, "app": "APP-MAIL", "control": "CTL-8", "scenario_id": "S-NOISE"},
    ]
    gt = [
        {
            "scenario_id": "S-EM",
            "expected_risk": "Payment queue lag",
            "expected_status": "emerging",
            "required_evidence": ["R1", "R2", "R3", "R4"],
            "earliest_day": 3,
            "latest_day": 5,
        },
        {
            "scenario_id": "S-NOISE",
            "expected_risk": "Unrelated noise",
            "expected_status": "none",
            "required_evidence": ["N1", "N2"],
            "earliest_day": 1,
            "latest_day": 5,
        },
    ]

    recs = normalize_raw_rows(rows)
    gt_entries = normalize_ground_truth(gt)
    report = evaluate_engine(recs, gt_entries)
    assert report["total_scenarios"] == 2
    assert report["passed"] == 2
    assert report["false_alerts"] == 0

    tuned = tune_thresholds(recs, gt_entries)
    assert tuned["best_report"]["passed"] == 2
