"""FastAPI application for Trace (UC04 Temporal Emergence)."""

from __future__ import annotations

import functools
import json
import re
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .assistant import AssistantService, ConfigError
from .auth import COOKIE_NAME, LOCAL_PRINCIPAL, AuthError, AuthService, Principal
from .config import get_settings
from .datasets import discover_datasets, resolve_dataset
from .db import Database
from .eval_harness import compare_methods, evaluate_challenge_version, evaluate_engine, labelled_versions
from .ingestion import load_dataset_from_path, normalize_entities, normalize_ground_truth, normalize_raw_rows
from .replay import ReplayEngine
from .schemas import BotExplainRequest, QARequest, ReviewActionRequest, SeedPayload
from .uploads import UploadError, load_upload


settings = get_settings()
db = Database(settings.database_url)
auth = AuthService(db, settings)
auth.ensure_bootstrap_admin()
assistant = AssistantService(settings, db=db)
engine = ReplayEngine(settings=settings, auto_load_store=True, assistant=assistant)

app = FastAPI(
    title="Trace — UC04 Temporal Emergence",
    description="AI- and Knowledge Graph-based emerging risk intelligence with human-in-the-loop review.",
    version="2.1.0",
)

# Same-origin by default (the UI is served by this app). Set TRACE_CORS_ORIGINS for other front-ends.
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

# Endpoints reachable without signing in (everything else under /api requires a session).
PUBLIC_API = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/register"}

# One engine, one clock: every request that reads or mutates engine state is serialised (ISS-11).
ENGINE_LOCK = threading.RLock()


def locked(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with ENGINE_LOCK:
            return fn(*args, **kwargs)

    return wrapper


def _request_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(COOKIE_NAME)


@app.middleware("http")
async def require_session(request: Request, call_next):
    path = request.url.path
    if not settings.auth_enabled:
        request.state.principal = LOCAL_PRINCIPAL
    elif path.startswith("/api/"):
        principal = auth.resolve(_request_token(request))
        request.state.principal = principal
        if principal is None and path not in PUBLIC_API and request.method != "OPTIONS":
            return JSONResponse({"detail": "Sign in required."}, status_code=401)
    return await call_next(request)


def principal_of(request: Request) -> Principal:
    p = getattr(request.state, "principal", None)
    if p is None:
        raise HTTPException(status_code=401, detail="Sign in required.")
    return p


def require_admin(request: Request) -> Principal:
    p = principal_of(request)
    if not p.is_admin:
        raise HTTPException(status_code=403, detail="Administrator role required.")
    return p


_label_cache: dict[str, str] = {}


def dataset_label(name: str) -> str:
    """Readable name for the active dataset (stored uploads are keyed as db:<id>)."""
    if not name.startswith("db:"):
        return name
    if name not in _label_cache:
        ds = db.get_dataset(name[3:])
        _label_cache[name] = ds.name if ds else name
    return _label_cache[name]


def _current_day_payload(day: int, review_as_of: int | None = None) -> dict[str, Any]:
    if day < 0 or day > engine.max_day:
        raise HTTPException(status_code=400, detail=f"Day {day} out of range [0, {engine.max_day}].")
    if day > engine.current_day:
        # Reads never move the shared replay clock; advancing is an explicit POST action (ISS-12).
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
        "dataset_label": dataset_label(engine.dataset_name),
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
        "database": db.backend,
        "auth_enabled": settings.auth_enabled,
        "assistant_mode": "llm" if assistant.llm_available() else "deterministic",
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
async def seed_upload(
    request: Request,
    files: list[UploadFile] | None = File(default=None),
    file: UploadFile | None = File(default=None),
    clear_existing: bool = True,
    run_all: bool = True,
    store: bool = True,
) -> dict[str, Any]:
    """Upload one or more files (CSVs of a challenge folder, a zip, or one flat records file).

    The data is parsed, every signal is computed from it, and (store=true) the original files are
    saved to the dataset library in the database so the dataset can be re-loaded later."""
    who = principal_of(request)
    uploads = list(files or []) + ([file] if file is not None else [])
    max_bytes = int(settings.max_upload_mb * 1024 * 1024)
    blobs: list[tuple[str, bytes]] = []
    total = 0
    for up in uploads:
        data = await up.read(max_bytes + 1 - total)
        total += len(data)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail=f"Upload exceeds the {settings.max_upload_mb:g} MB limit.")
        blobs.append((up.filename or "upload.csv", data))
    try:
        loaded = load_upload(blobs, max_bytes)
    except UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    names = [n for n, _ in blobs]
    ds_name = Path(names[0]).stem if len(names) == 1 else f"upload-{loaded.sha256[:8]}"
    summary_meta = loaded.summary()
    stored_id: str | None = None
    if store:
        existing = db.find_dataset_by_hash(loaded.sha256)
        if existing is not None:
            stored_id = existing.id
            ds_name = existing.name
        else:
            stored_id = db.store_dataset(
                name=ds_name,
                files=[(Path(n).name, b) for n, b in blobs],
                sha256=loaded.sha256,
                uploaded_by=who.username,
                adapter=loaded.adapter,
                records=[r.model_dump() for r in loaded.records],
                entities_count=len(loaded.entities),
                max_day=summary_meta["max_day"],
                summary=summary_meta,
            )

    with ENGINE_LOCK:
        summary = engine.load_dataset(
            loaded.records,
            loaded.ground_truth,
            entities=loaded.entities,
            dataset_name=f"db:{stored_id}" if stored_id else ds_name,
            clear_existing=clear_existing,
            persist=True,
            log_seed=True,
        )
        engine.audit.log(
            event_type="DATASET_UPLOAD",
            actor=who.username,
            payload={"files": loaded.files, "sha256": loaded.sha256, "adapter": loaded.adapter, "stored_id": stored_id},
        )
        if run_all and engine.max_day > 0:
            engine.run_all(log_audit=True)
        cur_day = engine.current_day
    return {
        "message": f"Loaded {len(loaded.files)} file(s) as '{ds_name}'.",
        **summary,
        "current_day": cur_day,
        "stored_dataset_id": stored_id,
        "parse_summary": summary_meta,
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
    for ds in db.list_datasets():
        did = f"db:{ds.id}"
        items.append(
            {
                "id": did,
                "name": ds.name,
                "kind": "stored",
                "path": f"database · uploaded by {ds.uploaded_by or 'unknown'}",
                "files": (ds.summary or {}).get("files", []),
                "file_count": ds.file_count,
                "size_bytes": ds.size_bytes,
                "modified": ds.created_at.isoformat() if ds.created_at else None,
                "fingerprint": ds.sha256[:16],
                "evaluation_labels_available": bool((ds.summary or {}).get("evaluation_labels")),
                "compatible": True,
                "issues": [],
                "active": did == engine.dataset_name,
                "uploaded_by": ds.uploaded_by,
                "adapter": ds.adapter,
                "last_loaded": {"records_loaded": ds.records_extracted, "entities_loaded": ds.entities_extracted, "max_day": ds.max_day},
            }
        )
    return {"active_dataset": engine.dataset_name, "database": db.backend, "datasets": items}


def _load_stored(dataset_id: str) -> tuple[Any, Any, Any, dict[str, Any]]:
    ds = db.get_dataset(dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail=f"Dataset 'db:{dataset_id}' not found.")
    try:
        loaded = load_upload(db.dataset_files(dataset_id), max_bytes=1 << 62)
    except UploadError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    entry = {"id": f"db:{ds.id}", "name": ds.name, "kind": "stored", "adapter": ds.adapter}
    return loaded.records, loaded.ground_truth, loaded.entities, entry


class GenerateRequest(BaseModel):
    seed: int | None = Field(None, ge=0, le=2_147_483_647)
    scenario: Literal["random", "risk", "null"] = "random"


GENERATE_LOCK = threading.Lock()
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


@app.post("/api/datasets/generate")
def generate_dataset(req: GenerateRequest, request: Request) -> dict[str, Any]:
    """Run generate_dataset_cli.py in-app: a new synthetic challenge folder (+ eval-only labels, ZIP, flat CSV).

    Generation never touches the active engine; the new folder is simply discovered like any other dataset.
    Its labels go to a sibling `_eval_only/` folder and are read only by the Evaluation Lab.
    """
    import generate_dataset_cli as gen

    argv = ["--into-app"] + (["--seed", str(req.seed)] if req.seed is not None else [])
    argv += {"risk": ["--risk"], "null": ["--no-risk"]}.get(req.scenario, [])
    if not GENERATE_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A dataset is already being generated. Try again when it finishes.")
    try:
        info = gen.run(gen.build_parser().parse_args(argv), app_data_dir=settings.data_dir)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Generation failed: {type(exc).__name__}: {exc}") from exc
    finally:
        GENERATE_LOCK.release()
    engine.audit.log(event_type="DATASET_GENERATE", actor=principal_of(request).username,
                     payload={"name": info["name"], "seed": info["seed"], "qa_pass": info["qa_pass"]})
    # Scenario parameters are evaluation-side knowledge: they are returned to the requester for the demo
    # log, but the dataset itself carries no labels and the runtime engine never sees these values.
    return {
        **{k: v for k, v in info.items() if k not in {"folder", "zip", "flat_csv"}},
        "dataset_id": f"generated/{info['name']}",
        "downloads": {k: f"/api/datasets/generated/{info['name']}/download?format={k}" for k, p in (("zip", info["zip"]), ("csv", info["flat_csv"])) if p},
    }


@app.get("/api/datasets/generated/{name}/download")
def download_generated(name: str, format: Literal["zip", "csv"] = "zip") -> FileResponse:
    if not _SAFE_NAME.match(name):
        raise HTTPException(status_code=400, detail="Invalid dataset name.")
    fname = f"{name}.zip" if format == "zip" else f"{name}_flat.csv"
    path = Path(settings.data_dir) / "generated" / "_exports" / fname
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"No {format} export for '{name}'.")
    return FileResponse(path, filename=fname, media_type="application/zip" if format == "zip" else "text/csv")


@app.post("/api/datasets/select")
@locked
def select_dataset(req: DatasetSelectRequest) -> dict[str, Any]:
    if req.dataset_id.startswith("db:"):
        records, gt, entities, entry = _load_stored(req.dataset_id[3:])
        summary = engine.load_dataset(
            records, gt, entities=entities, dataset_name=entry["id"], clear_existing=True, persist=True, log_seed=True
        )
        if req.run_all and engine.max_day > 0:
            engine.run_all(log_audit=True)
        return {"message": f"Loaded stored dataset '{entry['name']}'.", **summary, "current_day": engine.current_day, "dataset": entry}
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


@app.delete("/api/datasets/{dataset_id:path}")
def delete_dataset(dataset_id: str, request: Request) -> dict[str, Any]:
    """Remove an uploaded dataset from the database library (admin, or the user who uploaded it)."""
    who = principal_of(request)
    if not dataset_id.startswith("db:"):
        raise HTTPException(status_code=400, detail="Only uploaded (database) datasets can be deleted.")
    ds = db.get_dataset(dataset_id[3:])
    if ds is None:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found.")
    if not who.is_admin and ds.uploaded_by != who.username:
        raise HTTPException(status_code=403, detail="Only an administrator or the uploader can delete this dataset.")
    db.delete_dataset(ds.id)
    engine.audit.log(event_type="DATASET_DELETE", actor=who.username, payload={"dataset_id": dataset_id, "name": ds.name})
    return {"message": f"Deleted '{ds.name}' from the dataset library.", "active_dataset_unchanged": True}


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
def review_insight(insight_id: str, req: ReviewActionRequest, request: Request) -> dict[str, Any]:
    if settings.auth_enabled:
        # The signed-in user is the reviewer of record; the client cannot claim another identity.
        req = req.model_copy(update={"reviewer": principal_of(request).username})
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


_compare_cache: dict[str, Any] = {}


@app.get("/api/eval/compare")
def eval_compare() -> dict[str, Any]:
    """Baselines vs full model vs ablations on every labelled challenge folder (official A–E, held-out, generated).

    Runs separate engines (never the analyst engine); cached per dataset fingerprints + thresholds.
    """
    versions = labelled_versions(settings.data_dir, exclude=[settings.state_dir])
    if not versions:
        return {"versions": [], "methods": [], "message": "No labelled challenge datasets found."}
    with ENGINE_LOCK:
        cfg = engine.threshold_cfg
    key = json.dumps([[v[0], str(v[1].stat().st_mtime)] for v in versions] + [cfg.model_dump()], sort_keys=True, default=str)
    if key not in _compare_cache:
        _compare_cache.clear()
        _compare_cache[key] = compare_methods(versions, cfg)
    return _compare_cache[key]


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


# ----------------------------------------------------------------------------------------------
# Authentication
# ----------------------------------------------------------------------------------------------
class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


def _user_view(p: Principal | None) -> dict[str, Any] | None:
    return {"username": p.username, "role": p.role} if p else None


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(settings.session_hours * 3600),
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )


@app.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    p = getattr(request.state, "principal", None)
    return {
        "auth_enabled": settings.auth_enabled,
        "authenticated": p is not None,
        "user": _user_view(p),
        "registration_open": settings.auth_enabled and auth.registration_open(),
        "bootstrap_required": settings.auth_enabled and auth.user_count() == 0,
        "database": db.backend,
    }


@app.post("/api/auth/register")
def auth_register(body: Credentials, request: Request, response: Response) -> dict[str, Any]:
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled on this server.")
    current = getattr(request.state, "principal", None)
    # Open sign-up only for the very first account (becomes admin) or when explicitly enabled;
    # otherwise only an administrator can create accounts.
    if not auth.registration_open() and not (current and current.is_admin):
        raise HTTPException(status_code=403, detail="Registration is closed. Ask an administrator for an account.")
    try:
        created = auth.create_user(body.username, body.password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    engine.audit.log(event_type="AUTH_REGISTER", actor=(current.username if current else created.username), payload={"user": created.username, "role": created.role})
    if current is None:  # self sign-up: sign the new user in
        token, principal, _ = auth.login(body.username, body.password)
        _set_session_cookie(response, token)
        return {"user": _user_view(principal), "token": token}
    return {"user": _user_view(created)}


@app.post("/api/auth/login")
def auth_login(body: Credentials, response: Response) -> dict[str, Any]:
    if not settings.auth_enabled:
        return {"user": _user_view(LOCAL_PRINCIPAL), "token": None}
    try:
        token, principal, expires = auth.login(body.username, body.password)
    except AuthError as exc:
        engine.audit.log(event_type="AUTH_LOGIN_FAILED", actor="anonymous", payload={"username": body.username[:64]})
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    _set_session_cookie(response, token)
    engine.audit.log(event_type="AUTH_LOGIN", actor=principal.username, payload={"role": principal.role})
    return {"user": _user_view(principal), "token": token, "expires_at": expires.isoformat()}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, Any]:
    p = getattr(request.state, "principal", None)
    auth.logout(_request_token(request))
    response.delete_cookie(COOKIE_NAME, path="/")
    if p is not None and settings.auth_enabled:
        engine.audit.log(event_type="AUTH_LOGOUT", actor=p.username, payload={})
    return {"message": "Signed out."}


@app.get("/api/auth/me")
def auth_me(request: Request) -> dict[str, Any]:
    return {"user": _user_view(principal_of(request))}


@app.post("/api/auth/password")
def auth_password(body: PasswordChange, request: Request, response: Response) -> dict[str, Any]:
    p = principal_of(request)
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled on this server.")
    try:
        auth.change_password(p, body.current_password, body.new_password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    token, principal, _ = auth.login(p.username, body.new_password)
    _set_session_cookie(response, token)
    engine.audit.log(event_type="AUTH_PASSWORD_CHANGED", actor=p.username, payload={})
    return {"message": "Password changed. Other sessions were signed out.", "token": token}


# ----------------------------------------------------------------------------------------------
# AI assistant: configuration + chat
# ----------------------------------------------------------------------------------------------
class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=100)
    day: int | None = None
    insight_id: str | None = None
    entity_id: str | None = None


@app.get("/api/assistant/config")
def assistant_config() -> dict[str, Any]:
    return assistant.public_view()


@app.put("/api/assistant/config")
def assistant_config_update(patch: dict[str, Any], request: Request) -> dict[str, Any]:
    who = require_admin(request)
    try:
        view = assistant.update(patch, updated_by=who.username)
    except ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Prompts can be long: audit which fields changed, not their full text.
    engine.audit.log(event_type="ASSISTANT_CONFIG_UPDATE", actor=who.username, payload={"fields": sorted(patch.keys())})
    return view


@app.delete("/api/assistant/config")
def assistant_config_reset(request: Request) -> dict[str, Any]:
    who = require_admin(request)
    view = assistant.reset()
    engine.audit.log(event_type="ASSISTANT_CONFIG_RESET", actor=who.username, payload={})
    return view


@app.post("/api/assistant/test")
def assistant_test(request: Request) -> dict[str, Any]:
    require_admin(request)
    return assistant.test_connection()


@app.post("/api/assistant/chat")
def assistant_chat(req: ChatRequest, request: Request) -> dict[str, Any]:
    who = principal_of(request)
    with ENGINE_LOCK:
        res = engine.chat([m.model_dump() for m in req.messages], day=req.day, insight_id=req.insight_id, entity_id=req.entity_id)
        engine.audit.log(
            event_type="ASSISTANT_CHAT",
            actor=who.username,
            day=res.get("day"),
            payload={"mode": res.get("mode"), "citations": res.get("citations", [])[:20], "rejected_ids": res.get("rejected_ids", [])},
        )
    return res


FRONTEND_DIR = settings.base_dir / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(str(FRONTEND_DIR / "index.html"))
