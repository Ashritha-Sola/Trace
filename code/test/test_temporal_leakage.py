"""Regression tests: historical record queries must never expose evidence from after the requested day."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import AppSettings
from backend.app.ingestion import normalize_raw_rows
from backend.app.replay import ReplayEngine

ROWS = [
    {"id": f"REC-{d}", "type": t, "day": d, "text": f"Card gateway timeout signal day {d}", "severity": 2 + (d % 3),
     "app": "APP-GW", "control": "CTL-1", "process": "PRC-AUTH"}
    for d, t in [(1, "issue"), (2, "defect"), (3, "incident"), (5, "kri"), (8, "control_failure"), (10, "incident")]
] + [
    {"id": "OTHER-4", "type": "issue", "day": 4, "text": "Unrelated treasury report delay", "severity": 1, "app": "APP-TRS"},
]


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


def _days(page: dict) -> list[int]:
    return [r["day"] for r in page["records"]]


def test_entity_records_respect_requested_day(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)

    page = eng.get_paginated_records(day=4, entity_id="APP-GW")
    assert page["total"] == 3
    assert max(_days(page)) <= 4
    assert {r["id"] for r in page["records"]} == {"REC-1", "REC-2", "REC-3"}

    # Entity query must agree with the unfiltered query restricted to the same entity and day
    plain = eng.get_paginated_records(day=4, search="APP-GW")
    assert page["total"] == plain["total"]

    # Entity detail (already day-aware) and the record listing must report the same evidence count
    detail = eng.kg.get_entity_detail("APP-GW", max_day=4)
    assert detail is not None and detail["error_count"] == page["total"]


def test_records_never_exceed_replay_clock(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.seek_day(5, log_audit=False)

    for kwargs in ({}, {"day": 9}, {"day": 99}, {"entity_id": "APP-GW"}, {"entity_id": "APP-GW", "day": 99}):
        page = eng.get_paginated_records(**kwargs)
        assert page["records"], kwargs
        assert max(_days(page)) <= 5, kwargs

    assert eng.get_paginated_records(day=99)["total"] == 5  # REC-1,2,3,5 + OTHER-4


def test_current_day_behaviour_unchanged(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)
    assert eng.get_paginated_records(entity_id="APP-GW")["total"] == 6
    assert eng.get_paginated_records()["total"] == 7
    # Pre-replay dataset browse (clock at 0) still lists the whole seeded dataset
    eng.reset_clock()
    assert eng.get_paginated_records()["total"] == 7


def test_api_records_endpoint_has_no_future_leakage(tmp_path: Path) -> None:
    from backend.app import main

    original = main.engine
    main.engine = _engine(tmp_path)
    try:
        client = TestClient(main.app)
        assert client.post("/api/replay/run-all").status_code == 200
        res = client.get("/api/records", params={"entity_id": "APP-GW", "day": 3, "limit": 50})
        assert res.status_code == 200
        body = res.json()
        assert body["total"] == 3 and max(_days(body)) <= 3
    finally:
        main.engine = original
