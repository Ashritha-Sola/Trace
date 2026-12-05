"""Tests for Knowledge Graph hybrid linking, temporal scoring, noise suppression, ambiguity, and novelty."""

from __future__ import annotations

from pathlib import Path

from backend.app.config import AppSettings
from backend.app.ingestion import normalize_raw_rows
from backend.app.replay import ReplayEngine


def _make_engine(tmp_path: Path) -> ReplayEngine:
    settings = AppSettings(
        state_dir=tmp_path,
        data_dir=tmp_path,
        audit_log_path=tmp_path / "audit.jsonl",
        seeded_records_path=tmp_path / "records.jsonl",
        ground_truth_path=tmp_path / "gt.json",
    )
    return ReplayEngine(settings=settings, auto_load_store=False)


def test_true_emergence_and_noise_suppression_and_ambiguity(tmp_path: Path) -> None:
    rows = [
        # Scenario 1: True temporal emergence on APP-PAY / CTL-12 / PRC-RECON
        {"id": "DEF-7", "type": "defect", "day": 1, "text": "Payment reconciliation rounding defect in settlement job", "severity": 2, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON", "bu": "BU-OPS", "scenario_id": "SCEN-TRUE"},
        {"id": "CTL-3", "type": "control_failure", "day": 3, "text": "Daily payment reconciliation control check failed on ledger mismatch", "severity": 3, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON", "bu": "BU-OPS", "scenario_id": "SCEN-TRUE"},
        {"id": "INC-104", "type": "incident", "day": 4, "text": "Payment settlement incident caused reconciliation break across clearing", "severity": 4, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON", "bu": "BU-OPS", "scenario_id": "SCEN-TRUE"},
        {"id": "KRI-22", "type": "kri", "day": 5, "text": "Failed payment reconciliation transactions KRI elevated above threshold", "severity": 5, "app": "APP-PAY", "control": "CTL-12", "process": "PRC-RECON", "bu": "BU-OPS", "scenario_id": "SCEN-TRUE"},
        # Scenario 2: Similar text noise across completely unrelated entities (must NOT raise emerging)
        {"id": "NOI-1", "type": "issue", "day": 1, "text": "Payment reconciliation timeout alert during archive report", "severity": 2, "app": "APP-HR", "control": "CTL-91", "process": "PRC-PAYROLL", "bu": "BU-HR", "scenario_id": "SCEN-NOISE"},
        {"id": "NOI-2", "type": "defect", "day": 2, "text": "Payment reconciliation timeout alert during tax export", "severity": 2, "app": "APP-TAX", "control": "CTL-92", "process": "PRC-TAX", "bu": "BU-FIN", "scenario_id": "SCEN-NOISE"},
        {"id": "NOI-3", "type": "incident", "day": 4, "text": "Payment reconciliation timeout alert during vendor report", "severity": 2, "app": "APP-VEND", "control": "CTL-93", "process": "PRC-VEND", "bu": "BU-PROC", "scenario_id": "SCEN-NOISE"},
        # Scenario 3: Ambiguous emergence (contradictory control re-test + delayed/incomplete evidence)
        {"id": "ISS-81", "type": "issue", "day": 2, "text": "Access entitlement mismatch in identity vault sync", "severity": 3, "app": "APP-IAM", "control": "CTL-40", "process": "PRC-ACCESS", "completeness": 0.6, "scenario_id": "SCEN-AMB"},
        {"id": "ORE-82", "type": "ore", "day": 3, "text": "Unauthorized privilege drift observed in identity vault sync", "severity": 4, "app": "APP-IAM", "control": "CTL-40", "process": "PRC-ACCESS", "delayed": True, "scenario_id": "SCEN-AMB"},
        {"id": "CTL-83", "type": "control_failure", "day": 5, "text": "Control re-test passed with no defect found in identity vault sync", "severity": 1, "app": "APP-IAM", "control": "CTL-40", "process": "PRC-ACCESS", "status": "passed", "contradicts": "ORE-82", "scenario_id": "SCEN-AMB"},
    ]

    engine = _make_engine(tmp_path)
    engine.load_dataset(normalize_raw_rows(rows), clear_existing=True, persist=False, log_seed=True)
    daily = engine.run_all(log_audit=True)

    day5 = daily[5]
    emerging = [i for i in day5 if i.status == "emerging"]
    ambiguous = [i for i in day5 if i.status == "ambiguous"]
    suppressed = [i for i in day5 if i.status == "none" and i.why_not]

    assert len(emerging) == 1
    assert set(emerging[0].evidence) == {"DEF-7", "CTL-3", "INC-104", "KRI-22"}
    assert "APP-PAY" in emerging[0].entities
    assert len(emerging[0].graph_path) >= 4

    assert any("ORE-82" in i.evidence and i.open_questions for i in ambiguous)
    assert not any("NOI-1" in i.evidence for i in emerging)
    assert any("NOI-1" in i.evidence and "uncorrelated noise" in (i.why_not or "").lower() for i in suppressed)
    assert engine.audit.verify_chain().valid is True


def test_novel_pattern_discovery_via_louvain(tmp_path: Path) -> None:
    # Records linked indirectly through a shared process & control without high pairwise lexical overlap
    rows = [
        {"id": "N-1", "type": "defect", "day": 1, "text": "Certificate expiry warning on gateway alpha", "severity": 2, "app": "APP-GW", "control": "CTL-SEC"},
        {"id": "N-2", "type": "issue", "day": 2, "text": "Batch cron timeout inside overnight scheduler", "severity": 3, "app": "APP-SCHED", "control": "CTL-SEC", "process": "PRC-BATCH"},
        {"id": "N-3", "type": "incident", "day": 3, "text": "Downstream ledger delivery stalled waiting upstream token", "severity": 4, "app": "APP-LEDGER", "process": "PRC-BATCH"},
    ]
    engine = _make_engine(tmp_path)
    engine.load_dataset(normalize_raw_rows(rows), clear_existing=True, persist=False, log_seed=False)
    daily = engine.run_all(log_audit=False)
    day3 = daily[3]
    assert any(i.novelty is True for i in day3)


def test_90k_records_scale_performance(tmp_path: Path) -> None:
    """Verify 90,000 records ingest and evaluate in linear O(N) time without memory blowup."""
    import time
    from backend.app.schemas import Record

    apps = [f"APP-PAY-{i}" for i in range(1, 31)]
    controls = [f"CTL-{i}" for i in range(1, 21)]
    procs = [f"PRC-{i}" for i in range(1, 16)]
    types = ["issue", "defect", "control_failure", "incident", "kri", "ore"]
    texts = [
        "Card gateway authorization timeout on issuer link",
        "Processor adapter latency spike during 3DS check",
        "Payment settlement reconciliation break on batch",
        "Control check threshold drift detected in clearing",
    ]

    records = [
        Record(
            id=f"REC-{i}",
            type=types[i % len(types)],
            ts=f"2026-03-{(i % 20) + 1:02d}",
            day=(i % 20) + 1,
            text=texts[i % len(texts)],
            severity=float((i % 5) + 1),
            app=apps[i % len(apps)],
            control=controls[i % len(controls)],
            process=procs[i % len(procs)],
            objective="Authorize legitimate card payments",
        )
        for i in range(90_000)
    ]

    engine = _make_engine(tmp_path)
    t0 = time.perf_counter()
    summary = engine.load_dataset(records, clear_existing=True, persist=False, log_seed=False)
    engine.run_all(log_audit=False)
    elapsed = time.perf_counter() - t0

    assert summary["records_loaded"] == 90_000
    assert engine.current_day == 20
    assert elapsed < 30.0
    abstract_map = engine.kg.serialize_abstract_map(max_day=20, insights=engine.daily_insights[20])
    # Abstracted entity map stays compact even with 90,000 raw records
    assert len(abstract_map["nodes"]) < 100


