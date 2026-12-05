"""High-throughput data ingestion, schema normalization, and persistence for Risk Radar (90K+ records)."""

from __future__ import annotations

import json
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd

from .challenge_adapter import is_challenge_folder, load_challenge_folder
from .config import load_column_mapping
from .schemas import ArtifactType, EntityMetadata, GroundTruthEntry, Record


VALID_TYPES: set[str] = {"issue", "ore", "incident", "control_failure", "defect", "kri"}


def _build_column_lookup(sample_keys: set[str], aliases: dict[str, list[str]]) -> dict[str, str]:
    """Resolve canonical field -> actual column key once per batch for fast 90K ingestion."""
    lower_to_orig = {str(k).strip().lower(): k for k in sample_keys}
    resolved: dict[str, str] = {}
    for canonical, alias_list in aliases.items():
        for alias in alias_list:
            orig = lower_to_orig.get(alias.lower())
            if orig is not None:
                resolved[canonical] = orig
                break
    return resolved


def _clean_val(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, float) and pd.isna(val):
        return None
    sval = str(val).strip()
    if not sval or sval.lower() in {"nan", "none", "null"}:
        return None
    return val


def _normalize_type(raw_type: Any, filename_hint: str | None, type_map: dict[str, str]) -> ArtifactType:
    if raw_type is not None:
        cand = str(raw_type).strip().lower()
        if cand in type_map:
            mapped = type_map[cand]
            if mapped in VALID_TYPES:
                return mapped  # type: ignore[return-value]
        if cand in VALID_TYPES:
            return cand  # type: ignore[return-value]
        for key, mapped in type_map.items():
            if key in cand and mapped in VALID_TYPES:
                return mapped  # type: ignore[return-value]

    if filename_hint:
        stem = Path(filename_hint).stem.lower()
        for token in stem.replace("-", "_").split("_"):
            if token in type_map and type_map[token] in VALID_TYPES:
                return type_map[token]  # type: ignore[return-value]
            if token in VALID_TYPES:
                return token  # type: ignore[return-value]
    return "issue"


def _normalize_severity(raw_sev: Any, severity_map: dict[str, float]) -> float:
    if raw_sev is None:
        return 2.0
    if isinstance(raw_sev, (int, float)) and not pd.isna(raw_sev):
        return max(1.0, min(5.0, float(raw_sev)))
    s = str(raw_sev).strip().lower()
    if s in severity_map:
        return float(severity_map[s])
    try:
        return max(1.0, min(5.0, float(s)))
    except ValueError:
        return 2.0


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    return str(raw).strip().lower() in {"1", "true", "yes", "y", "delayed", "late"}


def _parse_completeness(raw: Any, app: str | None, control: str | None, process: str | None, bu: str | None, fm: str | None) -> float:
    if raw is not None:
        try:
            val = float(raw)
            if val > 1.0:
                val = val / 100.0
            return max(0.0, min(1.0, val))
        except (TypeError, ValueError):
            pass
    present = int(app is not None) + int(control is not None) + int(process is not None) + int(bu is not None) + int(fm is not None)
    if present == 0:
        return 0.45
    if present == 1:
        return 0.70
    return 1.0


def _parse_timestamp_to_dt(ts_str: str, cache: dict[str, datetime | None]) -> datetime | None:
    if ts_str in cache:
        return cache[ts_str]
    dt: datetime | None = None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            dt = datetime.strptime(ts_str[:19], fmt)
            break
        except ValueError:
            continue
    if dt is None:
        try:
            dt = pd.to_datetime(ts_str).to_pydatetime()
        except Exception:
            dt = None
    cache[ts_str] = dt
    return dt


def normalize_raw_rows(
    rows: list[dict[str, Any]],
    filename_hint: str | None = None,
    mapping: dict[str, Any] | None = None,
) -> list[Record]:
    """Normalize raw dicts into canonical Record objects with deterministic day indices (90K+ optimized)."""
    if not rows:
        return []
    cfg = mapping or load_column_mapping()
    aliases: dict[str, list[str]] = cfg.get("field_aliases", {})
    type_map: dict[str, str] = cfg.get("type_normalization", {})
    sev_map: dict[str, float] = cfg.get("severity_map", {})

    # Collect schema keys across sample rows (fast union if heterogeneous dicts)
    sample_keys: set[str] = set()
    for row in rows[:200]:
        sample_keys.update(row.keys())
    col_map = _build_column_lookup(sample_keys, aliases)
    known_alias_keys = {a.lower() for lst in aliases.values() for a in lst}

    ts_cache: dict[str, datetime | None] = {}
    prelim: list[dict[str, Any]] = []

    def get_f(row: dict[str, Any], canonical: str) -> Any:
        col = col_map.get(canonical)
        if col is not None and col in row:
            return _clean_val(row[col])
        # Fallback if later rows introduce a new column name
        for alias in aliases.get(canonical, (canonical,)):
            for k, v in row.items():
                if str(k).strip().lower() == alias.lower():
                    return _clean_val(v)
        return None

    for idx, row in enumerate(rows):
        raw_id = get_f(row, "id")
        rec_id = str(raw_id).strip() if raw_id is not None else f"REC-{idx + 1}"
        rec_type = _normalize_type(get_f(row, "type"), filename_hint, type_map)

        raw_ts = get_f(row, "ts")
        raw_day = get_f(row, "day")
        ts_str = str(raw_ts).strip() if raw_ts is not None else (f"Day-{raw_day}" if raw_day is not None else "Day-1")

        raw_text = get_f(row, "text")
        text = str(raw_text).strip() if raw_text is not None else f"{rec_type} event {rec_id}"
        severity = _normalize_severity(get_f(row, "severity"), sev_map)

        app = get_f(row, "app")
        control = get_f(row, "control")
        process = get_f(row, "process")
        bu = get_f(row, "bu")
        objective = get_f(row, "objective")
        failure_mode = get_f(row, "failure_mode")
        risk_theme = get_f(row, "risk_theme")
        scenario_id = get_f(row, "scenario_id")
        status = get_f(row, "status")
        contradicts = get_f(row, "contradicts")

        app_s = str(app).strip() if app is not None else None
        ctrl_s = str(control).strip() if control is not None else None
        proc_s = str(process).strip() if process is not None else None
        bu_s = str(bu).strip() if bu is not None else None
        obj_s = str(objective).strip() if objective is not None else None
        fm_s = str(failure_mode).strip() if failure_mode is not None else None

        completeness = _parse_completeness(get_f(row, "completeness"), app_s, ctrl_s, proc_s, bu_s, fm_s)
        delayed = _parse_bool(get_f(row, "delayed"))

        extra = {
            str(k): v
            for k, v in row.items()
            if str(k).strip().lower() not in known_alias_keys and _clean_val(v) is not None
        }

        explicit_day: int | None = None
        if raw_day is not None:
            try:
                explicit_day = int(float(raw_day))
            except (TypeError, ValueError):
                explicit_day = None

        dt = _parse_timestamp_to_dt(ts_str, ts_cache) if raw_ts is not None else None
        prelim.append(
            {
                "id": rec_id,
                "type": rec_type,
                "ts": ts_str,
                "explicit_day": explicit_day,
                "dt": dt,
                "text": text,
                "severity": severity,
                "app": app_s,
                "control": ctrl_s,
                "process": proc_s,
                "bu": bu_s,
                "objective": obj_s,
                "failure_mode": fm_s,
                "risk_theme": str(risk_theme).strip() if risk_theme is not None else None,
                "scenario_id": str(scenario_id).strip() if scenario_id is not None else None,
                "status": str(status).strip() if status is not None else None,
                "contradicts": str(contradicts).strip() if contradicts is not None else None,
                "completeness": completeness,
                "delayed": delayed,
                "extra": extra,
            }
        )

    dts = [item["dt"] for item in prelim if item["dt"] is not None]
    min_dt = min(dts).date() if dts else None

    records: list[Record] = []
    for item in prelim:
        day_val = item["explicit_day"]
        if day_val is None:
            if item["dt"] is not None and min_dt is not None:
                day_val = (item["dt"].date() - min_dt).days + 1
            else:
                day_val = 1
        records.append(
            Record(
                id=item["id"],
                type=item["type"],
                ts=item["ts"],
                day=max(1, int(day_val)),
                text=item["text"],
                severity=item["severity"],
                app=item["app"],
                control=item["control"],
                process=item["process"],
                bu=item["bu"],
                objective=item["objective"],
                failure_mode=item["failure_mode"],
                risk_theme=item["risk_theme"],
                scenario_id=item["scenario_id"],
                status=item["status"],
                contradicts=item["contradicts"],
                completeness=item["completeness"],
                delayed=item["delayed"],
                extra=item["extra"],
            )
        )

    records.sort(key=lambda r: (r.day, r.ts, r.id))
    return records


def normalize_entities(rows: list[dict[str, Any]]) -> list[EntityMetadata]:
    entities: list[EntityMetadata] = []
    for row in rows:
        eid = str(row.get("id") or row.get("entity_id") or row.get("name") or "").strip()
        if not eid:
            continue
        serves = row.get("serves") or []
        if isinstance(serves, str):
            serves = [s.strip() for s in serves.replace(";", ",").split(",") if s.strip()]
        depends_on = row.get("depends_on") or []
        if isinstance(depends_on, str):
            depends_on = [s.strip() for s in depends_on.replace(";", ",").split(",") if s.strip()]
        supports = row.get("supports") or []
        if isinstance(supports, str):
            supports = [s.strip() for s in supports.replace(";", ",").split(",") if s.strip()]
        known = {"id", "entity_id", "type", "name", "criticality", "serves", "depends_on", "supports"}
        extra = {k: v for k, v in row.items() if k not in known and _clean_val(v) is not None}
        entities.append(
            EntityMetadata(
                id=eid,
                type=str(row.get("type") or "application").strip().lower(),
                name=str(row.get("name") or eid).strip(),
                criticality=str(row.get("criticality") or "medium").strip().lower(),
                serves=list(serves),
                depends_on=list(depends_on),
                supports=list(supports),
                extra=extra,
            )
        )
    return entities


def _rows_from_bytes(name: str, data: bytes) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (record_rows, ground_truth_rows, entity_rows) from a single file's bytes."""
    lower = name.lower()
    if lower.endswith(".csv"):
        df = pd.read_csv(BytesIO(data))
        rows = df.to_dict(orient="records")
        if "ground_truth" in lower or "groundtruth" in lower:
            return [], rows, []
        if "entities" in lower or "catalogue" in lower or "catalog" in lower or "topology" in lower:
            return [], [], rows
        return rows, [], []
    if lower.endswith(".jsonl") or lower.endswith(".ndjson"):
        rows = [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]
        if "ground_truth" in lower or "groundtruth" in lower:
            return [], rows, []
        if "entities" in lower or "catalogue" in lower or "topology" in lower:
            return [], [], rows
        return rows, [], []
    if lower.endswith(".json"):
        obj = json.loads(data.decode("utf-8"))
        if isinstance(obj, list):
            if "ground_truth" in lower or "groundtruth" in lower:
                return [], obj, []
            if "entities" in lower or "catalogue" in lower or "topology" in lower:
                return [], [], obj
            return obj, [], []
        if isinstance(obj, dict):
            recs = obj.get("records", obj.get("events", obj.get("data", [])))
            gt = obj.get("ground_truth", obj.get("scenarios", []))
            ents = obj.get("entities", obj.get("catalogue", obj.get("topology", [])))
            if not recs and not gt and not ents and "expected_risk" in obj:
                return [], [obj], []
            return list(recs), list(gt), list(ents)
    if lower.endswith(".txt"):
        text = data.decode("utf-8").strip()
        if not text:
            return [], [], []
        if text.startswith("{") or text.startswith("["):
            try:
                return _rows_from_bytes(name + ".json", data)
            except json.JSONDecodeError:
                return _rows_from_bytes(name + ".jsonl", data)
        if "," in text.splitlines()[0]:
            return _rows_from_bytes(name + ".csv", data)
        return _rows_from_bytes(name + ".jsonl", data)
    return [], [], []


def load_records_from_path(path: Path) -> tuple[list[Record], list[GroundTruthEntry]]:
    """Backward-compatible loader returning (records, ground_truth)."""
    records, gt, _ = load_dataset_from_path(path)
    return records, gt


def load_dataset_from_path(path: Path) -> tuple[list[Record], list[GroundTruthEntry], list[EntityMetadata]]:
    """Load records, optional ground-truth, and optional entity catalogue from a file, directory, or zip."""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Seed path does not exist: {target}")

    if is_challenge_folder(target):
        records, entities, _ = load_challenge_folder(target)
        return records, [], entities

    raw_rows_with_hint: list[tuple[str, list[dict[str, Any]]]] = []
    gt_rows: list[dict[str, Any]] = []
    ent_rows: list[dict[str, Any]] = []

    if target.is_dir():
        for p in sorted(target.rglob("*")):
            if p.is_file() and p.suffix.lower() in {".csv", ".json", ".jsonl", ".ndjson", ".txt"}:
                recs, gt, ents = _rows_from_bytes(p.name, p.read_bytes())
                if recs:
                    raw_rows_with_hint.append((p.name, recs))
                if gt:
                    gt_rows.extend(gt)
                if ents:
                    ent_rows.extend(ents)
    elif target.suffix.lower() == ".zip":
        with zipfile.ZipFile(target, "r") as zf:
            for member in sorted(zf.namelist()):
                if member.endswith("/") or "__MACOSX" in member:
                    continue
                if Path(member).suffix.lower() in {".csv", ".json", ".jsonl", ".ndjson", ".txt"}:
                    recs, gt, ents = _rows_from_bytes(Path(member).name, zf.read(member))
                    if recs:
                        raw_rows_with_hint.append((Path(member).name, recs))
                    if gt:
                        gt_rows.extend(gt)
                    if ents:
                        ent_rows.extend(ents)
    else:
        recs, gt, ents = _rows_from_bytes(target.name, target.read_bytes())
        if recs:
            raw_rows_with_hint.append((target.name, recs))
        if gt:
            gt_rows.extend(gt)
        if ents:
            ent_rows.extend(ents)

    mapping = load_column_mapping()
    type_map: dict[str, str] = mapping.get("type_normalization", {})
    aliases: dict[str, list[str]] = mapping.get("field_aliases", {})
    combined_rows: list[dict[str, Any]] = []
    for hint, rows in raw_rows_with_hint:
        sample_keys = set(rows[0].keys()) if rows else set()
        col_map = _build_column_lookup(sample_keys, aliases)
        has_type_col = "type" in col_map
        for row in rows:
            copy = dict(row)
            if not has_type_col or _clean_val(copy.get(col_map["type"])) is None:
                copy["type"] = _normalize_type(None, hint, type_map)
            combined_rows.append(copy)

    records = normalize_raw_rows(combined_rows, mapping=mapping)
    ground_truth = normalize_ground_truth(gt_rows)
    entities = normalize_entities(ent_rows)
    return records, ground_truth, entities


def normalize_ground_truth(rows: list[dict[str, Any]]) -> list[GroundTruthEntry]:
    entries: list[GroundTruthEntry] = []
    for idx, row in enumerate(rows):
        sid = str(row.get("scenario_id") or row.get("scenario") or row.get("id") or f"SCEN-{idx + 1}")
        expected_risk = str(
            row.get("expected_risk") or row.get("expected_insight") or row.get("risk") or "Emerging risk"
        )
        raw_status = str(row.get("expected_status") or row.get("status") or "emerging").strip().lower()
        if raw_status not in {"emerging", "ambiguous", "unknown_pattern", "none"}:
            raw_status = "emerging"
        req_ev = row.get("required_evidence") or row.get("evidence") or []
        if isinstance(req_ev, str):
            req_ev = [s.strip() for s in req_ev.replace(";", ",").split(",") if s.strip()]
        aff_ent = row.get("affected_entities") or row.get("entities") or []
        if isinstance(aff_ent, str):
            aff_ent = [s.strip() for s in aff_ent.replace(";", ",").split(",") if s.strip()]
        earliest = int(row.get("earliest_day") or row.get("earliest_acceptable_day") or 1)
        latest = int(row.get("latest_day") or row.get("latest_acceptable_day") or 30)
        entries.append(
            GroundTruthEntry(
                scenario_id=sid,
                expected_risk=expected_risk,
                expected_status=raw_status,  # type: ignore[arg-type]
                required_evidence=list(req_ev),
                earliest_day=earliest,
                latest_day=latest,
                affected_entities=list(aff_ent),
            )
        )
    return entries


def save_seeded_store(
    records: list[Record],
    ground_truth: list[GroundTruthEntry],
    records_path: Path,
    gt_path: Path,
    entities: list[EntityMetadata] | None = None,
    entities_path: Path | None = None,
    dataset_name: str = "Default Dataset",
    dataset_meta_path: Path | None = None,
) -> None:
    records_path.parent.mkdir(parents=True, exist_ok=True)
    with records_path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(rec.model_dump_json() + "\n")
    gt_path.parent.mkdir(parents=True, exist_ok=True)
    with gt_path.open("w", encoding="utf-8") as fh:
        json.dump([gt.model_dump() for gt in ground_truth], fh, indent=2)
    if entities_path is not None:
        entities_path.parent.mkdir(parents=True, exist_ok=True)
        with entities_path.open("w", encoding="utf-8") as fh:
            json.dump([e.model_dump() for e in (entities or [])], fh, indent=2)
    if dataset_meta_path is not None:
        dataset_meta_path.parent.mkdir(parents=True, exist_ok=True)
        dataset_meta_path.write_text(json.dumps({"dataset_name": dataset_name}), encoding="utf-8")


def load_seeded_store(
    records_path: Path,
    gt_path: Path,
    entities_path: Path | None = None,
    dataset_meta_path: Path | None = None,
) -> tuple[list[Record], list[GroundTruthEntry], list[EntityMetadata], str]:
    records: list[Record] = []
    if records_path.exists():
        with records_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    records.append(Record.model_validate_json(line))
    gt: list[GroundTruthEntry] = []
    if gt_path.exists():
        raw = json.loads(gt_path.read_text(encoding="utf-8"))
        gt = [GroundTruthEntry(**item) for item in raw]
    entities: list[EntityMetadata] = []
    if entities_path is not None and entities_path.exists():
        raw_e = json.loads(entities_path.read_text(encoding="utf-8"))
        entities = [EntityMetadata(**item) for item in raw_e]
    dataset_name = "Default Dataset"
    if dataset_meta_path is not None and dataset_meta_path.exists():
        dataset_name = json.loads(dataset_meta_path.read_text(encoding="utf-8")).get("dataset_name", "Default Dataset")
    return records, gt, entities, dataset_name
