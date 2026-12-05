"""Tests for multi-format ingestion, schema normalization, and pyseed CLI."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from backend.app.ingestion import load_records_from_path
from pyseed import main as pyseed_main


def test_ingestion_csv_and_challenges_txt(tmp_path: Path) -> None:
    csv_file = tmp_path / "incidents.csv"
    csv_file.write_text(
        "event_id,date,description,impact,application,ctrl_id,business_process,org_unit\n"
        "INC-10,2026-03-01,Payment gateway reconciliation mismatch,High,APP-PAY,CTL-12,PRC-RECON,BU-OPS\n"
        "INC-11,2026-03-03,Ledger break after batch settlement,Critical,APP-PAY,CTL-12,PRC-RECON,BU-OPS\n",
        encoding="utf-8",
    )

    records, gt = load_records_from_path(csv_file)
    assert len(records) == 2
    assert records[0].id == "INC-10"
    assert records[0].type == "incident"
    assert records[0].day == 1
    assert records[1].day == 3
    assert records[1].severity == 5.0
    assert records[0].app == "APP-PAY"
    assert gt == []

    # Test challenges.txt formatted as JSONL
    challenges = tmp_path / "challenges.txt"
    challenges.write_text(
        json.dumps({"id": "DEF-1", "type": "defect", "day": 1, "text": "Rounding bug in fee calc", "severity": 2, "app": "APP-PAY", "control": "CTL-12"}) + "\n"
        + json.dumps({"id": "KRI-1", "type": "kri", "day": 2, "text": "Failed transactions KRI spike", "severity": 4, "app": "APP-PAY", "control": "CTL-12"}) + "\n",
        encoding="utf-8",
    )
    ch_recs, _ = load_records_from_path(challenges)
    assert len(ch_recs) == 2
    assert {r.type for r in ch_recs} == {"defect", "kri"}


def test_pyseed_zip_end_to_end(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RISK_RADAR_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("RISK_RADAR_AUDIT_LOG", str(tmp_path / "state" / "audit.jsonl"))
    monkeypatch.setenv("RISK_RADAR_SEEDED_RECORDS", str(tmp_path / "state" / "records.jsonl"))
    monkeypatch.setenv("RISK_RADAR_GROUND_TRUTH", str(tmp_path / "state" / "gt.json"))

    zip_path = tmp_path / "pack.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "signals.json",
            json.dumps(
                {
                    "records": [
                        {"id": "DEF-1", "type": "defect", "day": 1, "text": "Payment reconciliation rounding defect", "severity": 2, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON"},
                        {"id": "CTL-2", "type": "control_failure", "day": 2, "text": "Payment reconciliation control failure", "severity": 3, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON"},
                        {"id": "INC-3", "type": "incident", "day": 4, "text": "Payment reconciliation incident queue backlog", "severity": 4, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON"},
                        {"id": "KRI-4", "type": "kri", "day": 5, "text": "Payment failed transaction reconciliation KRI breached", "severity": 5, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON"},
                    ],
                    "ground_truth": [
                        {
                            "scenario_id": "SCEN-1",
                            "expected_risk": "Payment reconciliation failure",
                            "expected_status": "emerging",
                            "required_evidence": ["DEF-1", "CTL-2", "INC-3", "KRI-4"],
                            "earliest_day": 3,
                            "latest_day": 6,
                        }
                    ],
                }
            ),
        )

    rc = pyseed_main([str(zip_path)])
    assert rc == 0
    assert (tmp_path / "state" / "records.jsonl").exists()
    assert (tmp_path / "state" / "audit.jsonl").exists()
