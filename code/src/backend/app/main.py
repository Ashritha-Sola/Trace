"""FastAPI application for Risk Radar (UC04 Temporal Emergence)."""

from __future__ import annotations

import functools
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from pydantic import BaseModel

from .config import get_settings
from .datasets import discover_datasets, resolve_dataset
from .eval_harness import evaluate_challenge_version, evaluate_engine
from .ingestion import load_dataset_from_path, normalize_entities, normalize_ground_truth, normalize_raw_rows
from .replay import ReplayEngine
from .schemas import BotExplainRequest, QARequest, ReviewActionRequest, SeedPayload


settings = get_settings()
engine = ReplayEngine(settings=settings, auto_load_store=True)

app = FastAPI(
    title="Risk Radar — UC04 Temporal Emergence",
    description="AI- and Knowledge Graph-based payment & operational emerging risk intelligence.",
    version="2.0.0",
)

# The UI is served from the same origin, so cross-origin access is off unless explicitly allowed.
_cors = [o.strip() for o in os.getenv("CORS_ALLOW_ORIGINS", "").split(",") if o.strip()]
if _cors:
    app.add_middleware(CORSMiddleware, allow_origins=_cors, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

# One engine, one clock: every request that reads or mutates engine state is serialised.
# (Sync endpoints run in a thread pool, so without this concurrent steps/reviews race.)
ENGINE_LOCK = threading.RLock()
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))
UPLOAD_SUFFIXES = {".csv", ".json", ".jsonl", ".ndjson", ".txt", ".zip"}


def locked(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with ENGINE_LOCK:
            return fn(*args, **kwargs)

    return wrapper


def _current_day_payload(day: int, review_as_of: int | None = None) -> dict[str, Any]:
    if day < 0 or day > engine.max_day:
        raise HTTPException(status_code=400, detail=f"Day {day} out of range [0, {engine.max_day}].")
    if day > engine.current_day:
        # Reads never move the shared replay clock; advancing is an explicit POST action.
        raise HTTPException(
            status_code=409,
            detail=f"Day {day} has not been processed yet (replay clock is at Day {engine.current_day}). "
            "Use POST /api/replay/seek/{day} to advance.",
        )
    insights = engine.daily_insights.get(day, []) if day > 0 else []
    diff = engine.daily_diffs.get(day) if day > 0 else None
    abstract_map = engine.kg.serialize_abstract_map(max_day=day, insights=insights)
    day_recs = engine.records_by_day.get(day, [])
    ts_label = day_recs[0].ts[:10] if day_recs else (f"Day {day}" if day > 0 else "Pre-Replay")

    objectives_exposed = sorted(
        {obj for ins in insights if ins.status in {"emerging", "ambiguous", "unknown_pattern"} for obj in ins.objectives_exposed}
    )

    return {
        "dataset_name": engine.dataset_name,
        "day": day,
        "ts_label": ts_label,
        "current_day": engine.current_day,
        "max_day": engine.max_day,
        "total_records": len(engine.records),
        "records_received_today": len(day_recs),
        "objectives_exposed": objectives_exposed,
        # Default as-of view: only reviews made by `day`; pass review_as_of to include later (retrospective) ones
        "insights": engine.dump_insights(insights, as_of=day if review_as_of is None else review_as_of),
        "diff": diff.model_dump() if diff else None,
        "abstract_map": abstract_map,
        "graph": abstract_map,  # clean segregated entity topology
        "timeline": engine.get_timeline_summary(),
    }


@app.get("/api/health")
@locked
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "dataset_name": engine.dataset_name,
        "semantic_backend": engine.semantic.backend_name,
        "records_seeded": len(engine.records),
        "entities_seeded": len(engine.entities),
        "ground_truth_count": len(engine.ground_truth),
        "current_day": engine.current_day,
        "max_day": engine.max_day,
        "audit_valid": engine.audit.verify_chain().valid,
    }


@app.post("/api/seed")
@locked
def seed_json(payload: SeedPayload) -> dict[str, Any]:
    records = normalize_raw_rows(payload.records)
    if not records:
        raise HTTPException(status_code=422, detail="No usable records; the active dataset was not changed.")
    gt = normalize_ground_truth(payload.ground_truth)
    entities = normalize_entities(payload.entities)
    summary = engine.load_dataset(
        records,
        gt,
        entities=entities,
        dataset_name=payload.dataset_name,
        clear_existing=payload.clear_existing,
        persist=True,
        log_seed=True,
    )
    return {"message": "Dataset seeded successfully.", **summary}


@app.post("/api/seed/upload")
@locked
def seed_upload(file: UploadFile = File(...), clear_existing: bool = True, run_all: bool = True) -> dict[str, Any]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in UPLOAD_SUFFIXES:
        raise HTTPException(status_code=415, detail=f"Unsupported file type '{suffix or 'none'}'. Allowed: {', '.join(sorted(UPLOAD_SUFFIXES))}.")
    ds_name = Path(file.filename or "Uploaded Dataset").stem
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.")
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        records, gt, entities = load_dataset_from_path(tmp_path)
    except Exception as exc:  # parse errors leave the active dataset untouched
        raise HTTPException(status_code=422, detail=f"Could not parse '{file.filename}': {type(exc).__name__}: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)
    if not records:
        raise HTTPException(status_code=422, detail=f"'{file.filename}' contains no usable records; the active dataset was not changed.")

    summary = engine.load_dataset(
        records,
        gt,
        entities=entities,
        dataset_name=ds_name,
        clear_existing=clear_existing,
        persist=True,
        log_seed=True,
    )
    if run_all and engine.max_day > 0:
        engine.run_all(log_audit=True)
    return {
        "message": f"Seeded from uploaded file '{file.filename}'.",
        **summary,
        "current_day": engine.current_day,
    }


class DatasetSelectRequest(BaseModel):
    dataset_id: str
    run_all: bool = False


_dataset_summaries: dict[tuple[str, str], dict[str, Any]] = {}


@app.get("/api/datasets")
@locked
def list_datasets() -> dict[str, Any]:
    """Compatible datasets discovered under the data directory (metadata only; labels never exposed)."""
    items = discover_datasets(settings.data_dir, exclude=[settings.state_dir])
    for it in items:
        it["active"] = it["id"] == engine.dataset_name
        it["last_loaded"] = _dataset_summaries.get((it["id"], it["fingerprint"]))
    return {"active_dataset": engine.dataset_name, "datasets": items}


@app.post("/api/datasets/select")
@locked
def select_dataset(req: DatasetSelectRequest) -> dict[str, Any]:
    resolved = resolve_dataset(settings.data_dir, req.dataset_id, exclude=[settings.state_dir])
    if resolved is None:
        raise HTTPException(status_code=404, detail=f"Dataset '{req.dataset_id}' not found.")
    entry, path = resolved
    if not entry["compatible"]:
        raise HTTPException(status_code=422, detail={"message": f"Dataset '{req.dataset_id}' is not loadable.", "issues": entry["issues"]})
    try:
        records, gt, entities = load_dataset_from_path(path)
    except Exception as exc:  # parse/format errors leave the active dataset untouched
        raise HTTPException(status_code=422, detail=f"Could not load dataset '{req.dataset_id}': {type(exc).__name__}: {exc}") from exc
    if not records:
        raise HTTPException(status_code=422, detail=f"Dataset '{req.dataset_id}' contains no usable records.")

    # clear_existing isolates datasets: records, graph, insights, reviews, ground truth and caches are reset.
    # Ground truth is kept only for /api/eval; replay/detection never reads it.
    summary = engine.load_dataset(
        records, gt, entities=entities, dataset_name=entry["id"], clear_existing=True, persist=True, log_seed=True
    )
    _dataset_summaries[(entry["id"], entry["fingerprint"])] = {
        k: summary[k] for k in ("records_loaded", "entities_loaded", "max_day")
    }
    if req.run_all and engine.max_day > 0:
        engine.run_all(log_audit=True)
    return {"message": f"Loaded dataset '{entry['id']}'.", **summary, "current_day": engine.current_day, "dataset": entry}


@app.post("/api/replay/step")
@locked
def replay_step() -> dict[str, Any]:
    if engine.max_day == 0:
        return _current_day_payload(0)
    day = engine.step_day(log_audit=True)
    return _current_day_payload(day)


@app.post("/api/replay/seek/{day}")
@locked
def replay_seek(day: int) -> dict[str, Any]:
    if engine.max_day == 0 and day == 0:
        return _current_day_payload(0)
    resolved = engine.seek_day(day, log_audit=True)
    return _current_day_payload(resolved)


@app.post("/api/replay/run-all")
@locked
def replay_run_all() -> dict[str, Any]:
    if engine.max_day == 0:
        return _current_day_payload(0)
    engine.run_all(log_audit=True)
    return _current_day_payload(engine.current_day)


@app.post("/api/replay/reset")
@locked
def replay_reset() -> dict[str, Any]:
    engine.reset_clock()
    return _current_day_payload(0)


@app.get("/api/state")
@locked
def get_state() -> dict[str, Any]:
    return _current_day_payload(engine.current_day)


@app.get("/api/day/{day}")
@locked
def get_day(day: int, review_as_of: int | None = None) -> dict[str, Any]:
    return _current_day_payload(day, review_as_of)


@app.get("/api/entities/{entity_id}")
@locked
def get_entity(entity_id: str, day: int | None = None) -> dict[str, Any]:
    target_day = day if day is not None else engine.current_day
    detail = engine.kg.get_entity_detail(entity_id, max_day=target_day if target_day > 0 else None)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found in Knowledge Graph.")
    return detail


@app.get("/api/records")
@locked
def list_records(
    day: int | None = None,
    entity_id: str | None = None,
    artifact_type: str | None = None,
    search: str | None = None,
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    return engine.get_paginated_records(
        day=day,
        entity_id=entity_id,
        artifact_type=artifact_type,
        search=search,
        offset=max(0, offset),
        limit=max(1, min(500, limit)),
    )


@app.get("/api/insights")
@locked
def list_insights(day: int | None = None, status: str | None = None, review_as_of: int | None = None) -> dict[str, Any]:
    target_day = day if day is not None else engine.current_day
    insights = engine.daily_insights.get(target_day, [])
    if status:
        insights = [i for i in insights if i.status == status]
    as_of = target_day if review_as_of is None else review_as_of
    return {"day": target_day, "insights": engine.dump_insights(insights, as_of=as_of)}


@app.get("/api/insights/{insight_id}")
@locked
def get_insight(insight_id: str, review_as_of: int | None = None) -> dict[str, Any]:
    for d_insights in engine.daily_insights.values():
        for ins in d_insights:
            if ins.id == insight_id:
                return engine.dump_insights([ins], as_of=ins.day if review_as_of is None else review_as_of)[0]
    raise HTTPException(status_code=404, detail=f"Insight '{insight_id}' not found.")


@app.get("/api/hypotheses/{cluster_id}/history")
@locked
def hypothesis_history(cluster_id: str, day: int | None = None) -> dict[str, Any]:
    """Day-by-day progression of one hypothesis from stored snapshots, never beyond `day` or the replay clock."""
    history = engine.get_hypothesis_history(cluster_id, day=day)
    if history is None:
        raise HTTPException(status_code=404, detail=f"No assessments for hypothesis '{cluster_id}' up to the requested day.")
    return history


@app.post("/api/insights/{insight_id}/review")
@locked
def review_insight(insight_id: str, req: ReviewActionRequest) -> dict[str, Any]:
    updated = engine.record_review_action(insight_id, req)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Insight '{insight_id}' not found in current replay state.")
    insight = engine.dump_insights([updated], as_of=engine.current_day)[0]
    return {"message": f"Recorded reviewer decision '{req.decision}' for {insight_id}.", "insight": insight}


@app.get("/api/reviews")
@locked
def get_review_journal(day: int | None = None) -> dict[str, Any]:
    return {"reviews": engine.get_review_journal(day=day)}


@app.post("/api/noise/inject")
@locked
def inject_noise(day: int | None = None) -> dict[str, Any]:
    result = engine.inject_demo_noise(day=day)
    return {"message": "Injected uncorrelated noise records for live verification.", **result, "state": _current_day_payload(engine.current_day)}


@app.get("/api/audit")
@locked
def get_audit(limit: int = 200, event_type: str | None = None) -> dict[str, Any]:
    entries = engine.audit.read_entries(limit=limit, event_type=event_type)
    verification = engine.audit.verify_chain()
    return {
        "verification": verification.model_dump(),
        "entries": [e.model_dump() for e in entries],
    }


@app.get("/api/audit/verify")
@locked
def verify_audit() -> dict[str, Any]:
    return engine.audit.verify_chain().model_dump()


@app.get("/api/eval")
def run_evaluation() -> dict[str, Any]:
    # Snapshot under the lock, replay outside it: evaluation runs a separate engine and must not block analysts (ISS-10).
    with ENGINE_LOCK:
        records = list(engine.records)
        ground_truth = list(engine.ground_truth)
        dataset_name = engine.dataset_name
        cfg = engine.threshold_cfg
    if records and not ground_truth and dataset_name:
        # Challenge folders keep labels in a sibling `_eval_only/<ver>_eval.json`, read only on this path.
        resolved = resolve_dataset(settings.data_dir, dataset_name, exclude=[settings.state_dir])
        if resolved is not None and resolved[0].get("kind") == "challenge_folder":
            vdir = resolved[1]
            label_file = vdir.parent / "_eval_only" / f"{vdir.name}_eval.json"
            if label_file.exists():
                res = evaluate_challenge_version(vdir, json.loads(label_file.read_text(encoding="utf-8")), cfg)
                row = res["scenario_row"]
                return {
                    "total_scenarios": 1,
                    "passed": int(res["pass"]),
                    "failed": int(not res["pass"]),
                    "pass_rate": float(res["pass"]),
                    "false_alerts": res["false_alerts"],
                    "off_target_ambiguous": res["off_target_ambiguous"],
                    "final_state": res["final_state"],
                    "thresholds": cfg.thresholds,
                    "rolling_window_days": cfg.rolling_window_days,
                    "results": [row],
                }
    if not records or not ground_truth:
        return {
            "total_scenarios": len(ground_truth),
            "passed": 0,
            "failed": 0,
            "pass_rate": 0.0,
            "false_alerts": 0,
            "results": [],
            "message": "Seed both records and ground truth to run evaluation.",
        }
    return evaluate_engine(records, ground_truth, threshold_cfg=cfg, settings=settings)


@app.post("/api/bot/explain")
@locked
def bot_explain(req: BotExplainRequest) -> dict[str, Any]:
    return engine.bot_explain(
        entity_id=req.entity_id,
        insight_id=req.insight_id,
        question=req.question,
        day=req.day,
    )


@app.post("/api/qa")
@locked
def graph_qa(req: QARequest) -> dict[str, Any]:
    return engine.answer_question(req.question, day=req.day)


FRONTEND_DIR = settings.base_dir / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(str(FRONTEND_DIR / "index.html"))
