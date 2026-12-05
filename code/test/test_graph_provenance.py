"""Regression tests: graph relationship provenance and temporal validity (no future relationships in history)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import AppSettings
from backend.app.ingestion import normalize_raw_rows
from backend.app.replay import ReplayEngine
from backend.app.schemas import EntityMetadata

ENTITIES = [
    EntityMetadata(id="APP-GW", type="application", name="Card gateway", serves=["PRC-AUTH"], supports=["OBJ-AUTH"]),
    EntityMetadata(id="PRC-AUTH", type="process", name="Card authorization"),
    EntityMetadata(id="OBJ-AUTH", type="objective", name="Authorize legitimate payments"),
]


def _row(rid: str, day: int, **kw) -> dict:
    base = {"id": rid, "type": "incident", "day": day, "text": f"Card gateway authorization timeout {rid}", "severity": 3}
    return {**base, **kw}


ROWS = [
    _row("R1", 1, app="APP-GW", control="CTL-1", process="PRC-AUTH"),
    _row("R2", 2, app="APP-GW", control="CTL-1", process="PRC-AUTH"),
    _row("R3", 3, app="APP-GW", control="CTL-1", process="PRC-AUTH", contradicts="R2", type="kri"),
    # Day 6+: new application, control and objective appear only in the future relative to Day 3
    _row("R6", 6, app="APP-WAL", control="CTL-9", process="PRC-AUTH", objective="OBJ-WALLET"),
    _row("R7", 7, app="APP-WAL", control="CTL-9", process="PRC-AUTH", objective="OBJ-WALLET"),
    _row("R10", 10, app="APP-GW", control="CTL-9", process="PRC-AUTH"),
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
    eng.load_dataset(normalize_raw_rows(ROWS), entities=ENTITIES, clear_existing=True, persist=False, log_seed=False)
    return eng


def _edge_key(e: dict) -> tuple:
    return (e["source"], e["target"], e["relation"], e["provenance"], e["first_seen_day"])


def test_relationship_provenance_classification(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)
    g = eng.kg.graph

    # reference: catalogue-declared, known from Day 1, direction preserved
    serves = g["APP-GW"]["PRC-AUTH"]
    assert (serves["provenance"], serves["source"], serves["target"], serves["day"]) == ("reference", "APP-GW", "PRC-AUTH", 1)
    assert g["APP-GW"]["OBJ-AUTH"]["provenance"] == "reference"

    # observed: record -> its own fields, explicit contradiction
    assert g["R1"]["APP-GW"]["provenance"] == "observed"
    assert g["R3"]["R2"]["relation"] == "CONTRADICTS" and g["R3"]["R2"]["provenance"] == "observed"

    # derived: entity link from record co-occurrence, with lineage to the first record
    ctl = g["CTL-9"]["APP-WAL"]
    assert (ctl["relation"], ctl["provenance"], ctl["day"], ctl["derived_from_record"]) == ("CONTROLS", "derived", 6, "R6")

    # inferred: semantic/structural record links are never presented as observed
    hybrid = [d for _, _, d in g.edges(data=True) if d["relation"] == "HYBRID_LINK"]
    assert hybrid and all(d["provenance"] == "inferred" for d in hybrid)

    # every edge carries a provenance from the closed vocabulary
    assert {d["provenance"] for _, _, d in g.edges(data=True)} <= {"reference", "observed", "derived", "inferred"}

    amap = eng.kg.serialize_abstract_map(max_day=10)
    assert all({"provenance", "first_seen_day"} <= e.keys() for e in amap["edges"])
    assert all("first_seen_day" in n for n in amap["nodes"])


def test_historical_map_matches_live_snapshot(tmp_path: Path) -> None:
    """The Day-3 map served after replaying to Day 10 must equal the map produced live at Day 3."""
    eng = _engine(tmp_path)
    eng.seek_day(3, log_audit=False)
    live = eng.kg.serialize_abstract_map(max_day=3, insights=eng.daily_insights[3])
    live_detail = eng.kg.get_entity_detail("APP-GW", max_day=3)

    eng.run_all(log_audit=False)
    hist = eng.kg.serialize_abstract_map(max_day=3, insights=eng.daily_insights[3])
    hist_detail = eng.kg.get_entity_detail("APP-GW", max_day=3)

    assert {_edge_key(e) for e in hist["edges"]} == {_edge_key(e) for e in live["edges"]}
    assert sorted(hist["nodes"], key=lambda n: n["id"]) == sorted(live["nodes"], key=lambda n: n["id"])
    assert all(e["first_seen_day"] <= 3 for e in hist["edges"])
    assert not {"APP-WAL", "CTL-9", "OBJ-WALLET"} & {n["id"] for n in hist["nodes"]}

    for key in ("potential_reach", "inspect_paths", "error_count"):
        assert hist_detail[key] == live_detail[key], key
    assert {c["target"] for c in hist_detail["connected_entities"]} == {c["target"] for c in live_detail["connected_entities"]}
    assert "CTL-9" not in {c["target"] for c in hist_detail["connected_entities"]}

    # The Day-10 view does include the later relationships
    full = eng.kg.get_entity_detail("APP-GW", max_day=10)
    assert "CTL-9" in {c["target"] for c in full["connected_entities"]}


def test_detection_blast_radius_unchanged_by_default(tmp_path: Path) -> None:
    eng = _engine(tmp_path)
    eng.run_all(log_audit=False)
    assert eng.kg.get_blast_radius(["APP-GW"], max_hops=2) == eng.kg.get_blast_radius(["APP-GW"], max_hops=2, max_day=None)
    assert "CTL-9" in eng.kg.get_blast_radius(["APP-GW"], max_hops=2)
    assert "CTL-9" not in eng.kg.get_blast_radius(["APP-GW"], max_hops=2, max_day=3)


def test_api_day_and_entity_endpoints_hide_future_relationships(tmp_path: Path) -> None:
    from backend.app import main

    original = main.engine
    main.engine = _engine(tmp_path)
    try:
        client = TestClient(main.app)
        live3 = client.post("/api/replay/seek/3").json()["abstract_map"]
        client.post("/api/replay/run-all")
        hist3 = client.get("/api/day/3").json()["abstract_map"]
        assert {_edge_key(e) for e in hist3["edges"]} == {_edge_key(e) for e in live3["edges"]}

        ent = client.get("/api/entities/APP-GW", params={"day": 3}).json()
        assert all(c["first_seen_day"] <= 3 for c in ent["connected_entities"])
        assert {c["provenance"] for c in ent["connected_entities"]} <= {"reference", "observed", "derived", "inferred"}
    finally:
        main.engine = original
