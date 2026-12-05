"""Multi-CSV 90-Day Challenge Dataset Adapter with Diurnal Baseline Learning.

Reads a challenge folder (e.g., data/datasets/main) without reading _eval_only files,
learns per-(service, hour, weekday) quiet baseline distributions over Days 0-33,
and extracts meaningful multi-domain deviation signals + discrete operational events.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .schemas import EntityMetadata, Record


CHALLENGE_CORE_FILES = {"services.csv", "relationships.csv", "service_telemetry.csv", "incidents.csv"}


def is_challenge_folder(path: Path) -> bool:
    return path.is_dir() and all((path / f).exists() for f in CHALLENGE_CORE_FILES)


def load_challenge_folder(
    folder: Path, baseline_days: int | None = None
) -> tuple[list[Record], list[EntityMetadata], dict[str, Any]]:
    """Transform a multi-CSV challenge folder into EntityMetadata + canonical Records.

    Causality: every record is released on the day it was *observed* (``observed_ts``), never earlier;
    its event day is kept in ``extra``. Baseline statistics are learned from the first ``baseline_days``
    and statistical deviation signals are only emitted after that warm-up (the baseline is not known
    before it has been observed), so no signal depends on later data.
    """
    services_df = pd.read_csv(folder / "services.csv")
    controls_df = pd.read_csv(folder / "controls.csv") if (folder / "controls.csv").exists() else pd.DataFrame()
    risks_df = pd.read_csv(folder / "risks.csv") if (folder / "risks.csv").exists() else pd.DataFrame()
    rels_df = pd.read_csv(folder / "relationships.csv")

    # 1. Build EntityMetadata catalogue from reference CSVs
    svc_to_obj: dict[str, str] = {}
    serves_map: dict[str, list[str]] = defaultdict(list)
    depends_map: dict[str, list[str]] = defaultdict(list)
    supports_map: dict[str, list[str]] = defaultdict(list)
    svc_to_ctl: dict[str, str] = {}
    other_rels: dict[str, list[dict[str, str]]] = defaultdict(list)

    for _, row in rels_df.iterrows():
        src, tgt, rel = str(row["source_id"]), str(row["target_id"]), str(row["relation"])
        if rel == "serves":
            serves_map[src].append(tgt)
        elif rel == "depends_on":
            depends_map[src].append(tgt)
        elif rel == "supports_objective":
            supports_map[src].append(tgt)
            svc_to_obj[src] = tgt
        else:
            if rel == "monitors":
                svc_to_ctl.setdefault(tgt, src)
            # Every other declared relationship is kept as a typed reference edge (nothing dropped)
            other_rels[src].append({"target": tgt, "relation": rel})

    entities: list[EntityMetadata] = []
    svc_name_map: dict[str, str] = {}
    for _, row in services_df.iterrows():
        sid = str(row["service_id"])
        sname = str(row["name"])
        svc_name_map[sid] = sname
        obj = str(row.get("primary_objective_id") or svc_to_obj.get(sid) or "")
        if obj and obj not in supports_map[sid]:
            supports_map[sid].append(obj)
        svc_to_obj[sid] = obj
        entities.append(
            EntityMetadata(
                id=sid,
                type=str(row.get("type") or "application"),
                name=sname,
                criticality=str(row.get("criticality") or "medium"),
                serves=serves_map.get(sid, []),
                depends_on=depends_map.get(sid, []),
                supports=supports_map.get(sid, []),
            )
        )

    for _, row in risks_df.iterrows():
        rid = str(row["risk_id"])
        cat = str(row.get("category") or "risk")
        entities.append(
            EntityMetadata(
                id=rid,
                type="objective" if cat == "objective" else "risk_theme",
                name=str(row["name"]),
                criticality="high" if cat == "objective" else "medium",
            )
        )

    for _, row in controls_df.iterrows():
        cid = str(row["control_id"])
        entities.append(
            EntityMetadata(
                id=cid,
                type="control",
                name=str(row["name"]),
                criticality="medium",
            )
        )

    known_ids = {e.id for e in entities}
    for e in entities:
        e.relations = list(other_rels.get(e.id, []))
    for src in sorted(set(other_rels) - known_ids):  # relationship sources missing from the catalogue
        entities.append(EntityMetadata(id=src, type="entity", name=src, relations=list(other_rels[src])))

    # Determine Day-0 anchor from service_telemetry.csv
    tel_df = pd.read_csv(folder / "service_telemetry.csv")
    tel_ev = pd.to_datetime(tel_df["event_ts"], utc=True)
    day0 = tel_ev.min().normalize()

    def _to_day(ts_series: pd.Series) -> pd.Series:
        dt = pd.to_datetime(ts_series, utc=True)
        return ((dt.dt.normalize() - day0).dt.days + 1).astype(int)

    span_days = int(_to_day(tel_df["event_ts"]).max())
    if baseline_days is None:
        from .config import load_threshold_config

        baseline_days = int(load_threshold_config().adapter.get("baseline_days", 33))
    # Never let the learning window swallow most of a shorter dataset
    B = max(1, min(int(baseline_days), span_days // 2))

    def _obs_col(df: pd.DataFrame) -> pd.Series:
        col = "observed_ts" if "observed_ts" in df.columns else "event_ts"
        return _to_day(df[col])

    def _timing(event_day: int, obs_day: int) -> dict[str, Any]:
        release = max(int(event_day), int(obs_day))
        return {"day": release, "delayed": release > int(event_day), "extra": {"event_day": int(event_day), "observed_day": release}}

    records: list[Record] = []

    # Helper to resolve control & process/objective for a service
    def _svc_context(sid: str) -> tuple[str | None, str | None, str | None]:
        ctl = svc_to_ctl.get(sid)
        proc = serves_map[sid][0] if serves_map.get(sid) else None
        obj = svc_to_obj.get(sid) or None
        return ctl, proc, obj

    # 2. Telemetry Diurnal Baseline Deviation Aggregation (Days 1..90)
    tel_df = tel_df.copy()
    tel_df["day"] = _to_day(tel_df["event_ts"])
    tel_df["hour"] = tel_ev.dt.hour
    tel_df["is_wknd"] = (tel_ev.dt.day_of_week >= 5).astype(int)
    tel_df["obs_day"] = _obs_col(tel_df)

    base_tel = tel_df[tel_df["day"] <= B]
    lat_stats = base_tel.groupby(["service_id", "hour", "is_wknd"])["latency_ms"].agg(["mean", "std"]).reset_index()
    err_stats = base_tel.groupby(["service_id", "hour", "is_wknd"])["error_rate"].agg(["mean", "std"]).reset_index()
    tel_merged = tel_df.merge(lat_stats, on=["service_id", "hour", "is_wknd"], how="left")
    tel_merged = tel_merged.merge(err_stats, on=["service_id", "hour", "is_wknd"], how="left", suffixes=("_lat", "_err"))
    tel_merged["z_lat"] = (tel_merged["latency_ms"] - tel_merged["mean_lat"]) / tel_merged["std_lat"].clip(lower=2.0)
    tel_merged["z_err"] = (tel_merged["error_rate"] - tel_merged["mean_err"]) / tel_merged["std_err"].clip(lower=0.0005)
    tel_merged["z_comb"] = 0.55 * tel_merged["z_lat"] + 0.45 * tel_merged["z_err"]

    # Daily aggregate per service: emit KRI signal when sustained >= 4 anomalous hours (z >= 1.8) in a day
    daily_tel = (
        tel_merged.groupby(["service_id", "day"])
        .agg(
            anom_hours=("z_comb", lambda x: int((x >= 1.8).sum())),
            mean_z=("z_comb", "mean"),
            max_lat=("latency_ms", "max"),
            mean_err=("error_rate", "mean"),
            event_ts=("event_ts", "first"),
            obs_day=("obs_day", "max"),
            hour_count=("telemetry_id", "count"),
        )
        .reset_index()
    )
    for _, row in daily_tel.iterrows():
        sid = str(row["service_id"])
        d = int(row["day"])
        anom_h = int(row["anom_hours"])
        mean_z = float(row["mean_z"])
        ctl, proc, obj = _svc_context(sid)
        timing = _timing(d, int(row["obs_day"]))
        # Missing telemetry gap notice (e.g. < 20 hours collected in a day)
        if int(row["hour_count"]) < 20:
            records.append(
                Record(
                    id=f"TELGAP-{sid}-D{d}",
                    type="issue",
                    ts=str(row["event_ts"])[:10],
                    **timing,
                    text=f"Telemetry collection gap on {svc_name_map.get(sid, sid)}: only {int(row['hour_count'])}/24 hourly samples collected",
                    severity=2.0,
                    app=sid,
                    control=ctl,
                    process=proc,
                    objective=obj,
                    completeness=0.55,
                )
            )
        elif d > B and anom_h >= 4 and mean_z >= 1.2:
            sev = min(4.5, 2.0 + mean_z * 0.6)
            records.append(
                Record(
                    id=f"TELKRI-{sid}-D{d}",
                    type="kri",
                    ts=str(row["event_ts"])[:10],
                    **timing,
                    text=f"Sustained diurnal telemetry drift on {svc_name_map.get(sid, sid)}: {anom_h}h above baseline (z={mean_z:.2f}, error_rate={float(row['mean_err']):.4f})",
                    severity=round(sev, 2),
                    app=sid,
                    control=ctl,
                    process=proc,
                    objective=obj,
                )
            )

    # 3. Authorization Aggregates Diurnal Deviation (soft_decline_rate & timeout_rate)
    if (folder / "authorization_aggregates.csv").exists():
        auth_df = pd.read_csv(folder / "authorization_aggregates.csv")
        auth_ev = pd.to_datetime(auth_df["event_ts"], utc=True)
        auth_df["day"] = ((auth_ev.dt.normalize() - day0).dt.days + 1).astype(int)
        auth_df["hour"] = auth_ev.dt.hour
        auth_df["is_wknd"] = (auth_ev.dt.day_of_week >= 5).astype(int)
        auth_df["obs_day"] = _obs_col(auth_df)

        base_auth = auth_df[auth_df["day"] <= B]
        sd_stats = base_auth.groupby(["service_id", "hour", "is_wknd"])["soft_decline_rate"].agg(["mean", "std"]).reset_index()
        to_stats = base_auth.groupby(["service_id", "hour", "is_wknd"])["timeout_rate"].agg(["mean", "std"]).reset_index()
        am = auth_df.merge(sd_stats, on=["service_id", "hour", "is_wknd"], how="left")
        am = am.merge(to_stats, on=["service_id", "hour", "is_wknd"], how="left", suffixes=("_sd", "_to"))
        am["z_sd"] = (am["soft_decline_rate"] - am["mean_sd"]) / am["std_sd"].clip(lower=0.001)
        am["z_to"] = (am["timeout_rate"] - am["mean_to"]) / am["std_to"].clip(lower=0.0004)
        am["z_auth"] = 0.5 * am["z_sd"] + 0.5 * am["z_to"]

        daily_auth = (
            am.groupby(["service_id", "day"])
            .agg(
                anom_hours=("z_auth", lambda x: int((x >= 1.8).sum())),
                mean_z=("z_auth", "mean"),
                mean_sd=("soft_decline_rate", "mean"),
                event_ts=("event_ts", "first"),
                obs_day=("obs_day", "max"),
            )
            .reset_index()
        )
        for _, row in daily_auth.iterrows():
            if int(row["day"]) > B and int(row["anom_hours"]) >= 5 and float(row["mean_z"]) >= 1.25:
                sid = str(row["service_id"])
                d = int(row["day"])
                ctl, proc, obj = _svc_context(sid)
                sev = min(4.8, 2.2 + float(row["mean_z"]) * 0.6)
                records.append(
                    Record(
                        id=f"AUTHKRI-{sid}-D{d}",
                        type="kri",
                        ts=str(row["event_ts"])[:10],
                        **_timing(d, int(row["obs_day"])),
                        text=f"Payment authorization soft-decline and timeout creep on {svc_name_map.get(sid, sid)} (z={float(row['mean_z']):.2f}, soft_decline={float(row['mean_sd']):.4f})",
                        severity=round(sev, 2),
                        app=sid,
                        control=ctl,
                        process=proc,
                        objective=obj,
                    )
                )

    # 4. Security / Fraud Alerts (daily bursts significantly above Days 1-33 baseline mean + 2.2*std)
    if (folder / "security_fraud_alerts.csv").exists():
        sec_df = pd.read_csv(folder / "security_fraud_alerts.csv")
        sec_ev = pd.to_datetime(sec_df["event_ts"], utc=True)
        sec_df["day"] = ((sec_ev.dt.normalize() - day0).dt.days + 1).astype(int)
        sec_df["obs_day"] = _obs_col(sec_df)
        daily_sec = sec_df.groupby(["service_id", "day"]).agg(
            obs_day=("obs_day", "max"),
            cnt=("alert_id", "count"),
            max_sev=("severity", "max"),
            ctl=("control_id", "first"),
            desc=("description", "first"),
            event_ts=("event_ts", "first"),
        ).reset_index()
        base_sec_df = daily_sec[daily_sec["day"] <= B]
        sec_stats = base_sec_df.groupby("service_id")["cnt"].agg(["mean", "std"]).to_dict("index")
        for _, row in daily_sec.iterrows():
            sid = str(row["service_id"])
            st = sec_stats.get(sid, {"mean": 4.5, "std": 2.0})
            b_mean = float(st["mean"])
            b_std = float(st["std"]) if not np.isnan(st["std"]) else 2.0
            cutoff = max(8.0, b_mean + 2.2 * max(1.5, b_std))
            if int(row["cnt"]) >= cutoff and int(row["day"]) > B:
                _, proc, obj = _svc_context(sid)
                records.append(
                    Record(
                        id=f"SECBURST-{sid}-D{int(row['day'])}",
                        type="ore",
                        ts=str(row["event_ts"])[:10],
                        **_timing(int(row["day"]), int(row["obs_day"])),
                        text=f"Elevated security/fraud challenge alerts on {svc_name_map.get(sid, sid)} ({int(row['cnt'])} alerts vs {b_mean:.1f}/day baseline): {row['desc']}",
                        severity=float(row["max_sev"]),
                        app=sid,
                        control=str(row["ctl"]),
                        process=proc,
                        objective=obj,
                    )
                )

    # 5. Customer Impact (lagging feed with delayed observed_ts -> bursts above Days 1-33 baseline mean + 2.2*std)
    if (folder / "customer_impact.csv").exists():
        imp_df = pd.read_csv(folder / "customer_impact.csv")
        imp_ev = pd.to_datetime(imp_df["event_ts"], utc=True)
        imp_obs = pd.to_datetime(imp_df["observed_ts"], utc=True)
        imp_df["day"] = ((imp_ev.dt.normalize() - day0).dt.days + 1).astype(int)
        imp_df["obs_day"] = ((imp_obs.dt.normalize() - day0).dt.days + 1).astype(int)
        daily_imp = imp_df.groupby(["service_id", "day"]).agg(
            cnt=("impact_id", "count"),
            max_sev=("severity", "max"),
            obj=("objective_id", "first"),
            desc=("description", "first"),
            event_ts=("event_ts", "first"),
            obs_day=("obs_day", "max"),
        ).reset_index()
        base_imp_df = daily_imp[daily_imp["day"] <= B]
        imp_stats = base_imp_df.groupby("service_id")["cnt"].agg(["mean", "std"]).to_dict("index")
        for _, row in daily_imp.iterrows():
            sid = str(row["service_id"])
            st = imp_stats.get(sid, {"mean": 2.0, "std": 1.2})
            b_mean = float(st["mean"])
            b_std = float(st["std"]) if not np.isnan(st["std"]) else 1.2
            cutoff = max(6.0, b_mean + 2.2 * max(1.0, b_std))
            if int(row["cnt"]) >= cutoff and int(row["day"]) > B:
                ctl, proc, _ = _svc_context(sid)
                d = int(row["day"])
                records.append(
                    Record(
                        id=f"IMPBURST-{sid}-D{d}",
                        type="ore",
                        ts=str(row["event_ts"])[:10],
                        **_timing(d, int(row["obs_day"])),
                        text=f"Customer-impact escalation on {svc_name_map.get(sid, sid)} ({int(row['cnt'])} complaints vs {b_mean:.1f}/day): {row['desc']}",
                        severity=float(row["max_sev"]),
                        app=sid,
                        control=ctl,
                        process=proc,
                        objective=str(row["obj"]),
                    )
                )

    # 6. Discrete Incidents, Control Tests, Issues (within analysis days >= 1)
    if (folder / "incidents.csv").exists():
        inc_df = pd.read_csv(folder / "incidents.csv")
        inc_df["day"] = _to_day(inc_df["event_ts"])
        inc_df["obs_day"] = _obs_col(inc_df)
        for _, row in inc_df[inc_df["day"] >= 1].iterrows():
            sid = str(row["service_id"])
            _, proc, obj = _svc_context(sid)
            records.append(
                Record(
                    id=str(row["incident_id"]),
                    type="incident",
                    ts=str(row["event_ts"])[:10],
                    **_timing(int(row["day"]), int(row["obs_day"])),
                    text=str(row["description"]),
                    severity=float(row["severity"]),
                    app=sid,
                    control=str(row["control_id"]),
                    process=proc,
                    objective=obj,
                    status=str(row["status"]),
                )
            )

    if (folder / "control_tests.csv").exists():
        ct_df = pd.read_csv(folder / "control_tests.csv")
        ct_df["day"] = _to_day(ct_df["event_ts"])
        ct_df["obs_day"] = _obs_col(ct_df)
        for _, row in ct_df[ct_df["day"] >= 1].iterrows():
            sid = str(row["service_id"])
            _, proc, obj = _svc_context(sid)
            res_str = str(row["result"]).strip().lower()
            # Only ingest failed tests or passing re-tests on controls with prior failures (contradiction signal)
            records.append(
                Record(
                    id=str(row["test_id"]),
                    type="control_failure",
                    ts=str(row["event_ts"])[:10],
                    **_timing(int(row["day"]), int(row["obs_day"])),
                    text=str(row["notes"]),
                    severity=4.0 if res_str == "failed" else 1.0,
                    app=sid,
                    control=str(row["control_id"]),
                    process=proc,
                    objective=obj,
                    status=res_str,
                )
            )

    if (folder / "issues.csv").exists():
        iss_df = pd.read_csv(folder / "issues.csv")
        iss_df["day"] = _to_day(iss_df["event_ts"])
        iss_df["obs_day"] = _obs_col(iss_df)
        for _, row in iss_df[iss_df["day"] >= 1].iterrows():
            sid = str(row["service_id"])
            _, proc, obj = _svc_context(sid)
            records.append(
                Record(
                    id=str(row["issue_id"]),
                    type="issue",
                    ts=str(row["event_ts"])[:10],
                    **_timing(int(row["day"]), int(row["obs_day"])),
                    text=str(row["description"]),
                    severity=float(row["severity"]),
                    app=sid,
                    control=str(row["control_id"]),
                    process=proc,
                    objective=obj,
                    status=str(row["status"]),
                )
            )

    # Context events (ISS-17): changes/releases and business events are not risk signals, but they are plausible
    # alternative explanations. They are attached to the service catalogue, released on their observed day, and
    # surfaced only as explanatory counter-evidence (never used to score or gate).
    ent_by_id = {e.id: e for e in entities}
    for fname, id_col, kind_col, kind in (("changes_releases.csv", "change_id", "change_type", "change"),
                                          ("business_events.csv", "event_id", "event_type", "business_event")):
        if not (folder / fname).exists():
            continue
        cdf = pd.read_csv(folder / fname)
        if cdf.empty or "service_id" not in cdf.columns or "event_ts" not in cdf.columns:
            continue
        cdf["_day"] = _to_day(cdf["event_ts"])
        cdf["_obs"] = _obs_col(cdf)
        for _, row in cdf.iterrows():
            ent = ent_by_id.get(str(row["service_id"]))
            if ent is None:
                continue
            label = str(row.get(kind_col) or kind)
            if kind == "change" and pd.notna(row.get("risk_level")):
                label += f", {row['risk_level']} risk"
            ent.extra.setdefault("context_events", []).append({
                "id": str(row[id_col]), "kind": kind, "label": label,
                "day": max(int(row["_day"]), int(row["_obs"])), "text": str(row.get("description") or "")[:200],
            })

    # Deduplicate and sort
    records.sort(key=lambda r: (r.day, r.ts, r.id))
    meta = {
        "raw_telemetry_rows": len(tel_df),
        "extracted_signal_records": len(records),
        "baseline_days": B,
    }
    return records, entities, meta
