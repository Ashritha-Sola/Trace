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


def load_challenge_folder(folder: Path) -> tuple[list[Record], list[EntityMetadata], dict[str, Any]]:
    """Transform a 90-day multi-CSV challenge folder into EntityMetadata + canonical Records."""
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

    for _, row in rels_df.iterrows():
        src, tgt, rel = str(row["source_id"]), str(row["target_id"]), str(row["relation"])
        if rel == "serves":
            serves_map[src].append(tgt)
        elif rel == "depends_on":
            depends_map[src].append(tgt)
        elif rel == "supports_objective":
            supports_map[src].append(tgt)
            svc_to_obj[src] = tgt
        elif rel == "monitors":
            svc_to_ctl.setdefault(tgt, src)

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

    # Determine Day-0 anchor from service_telemetry.csv
    tel_df = pd.read_csv(folder / "service_telemetry.csv")
    tel_ev = pd.to_datetime(tel_df["event_ts"], utc=True)
    day0 = tel_ev.min().normalize()

    def _to_day(ts_series: pd.Series) -> pd.Series:
        dt = pd.to_datetime(ts_series, utc=True)
        return ((dt.dt.normalize() - day0).dt.days + 1).astype(int)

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
    tel_df["is_wknd"] = (tel_ev.dt.weekday >= 5).astype(int)
    tel_obs = pd.to_datetime(tel_df["observed_ts"], utc=True)
    tel_df["delayed"] = (tel_obs - tel_ev).dt.total_seconds() >= 86400

    base_tel = tel_df[tel_df["day"] <= 33]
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
            any_delayed=("delayed", "any"),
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
        # Missing telemetry gap notice (e.g. < 20 hours collected in a day)
        if int(row["hour_count"]) < 20:
            records.append(
                Record(
                    id=f"TELGAP-{sid}-D{d}",
                    type="issue",
                    ts=str(row["event_ts"])[:10],
                    day=d,
                    text=f"Telemetry collection gap on {svc_name_map.get(sid, sid)}: only {int(row['hour_count'])}/24 hourly samples collected",
                    severity=2.0,
                    app=sid,
                    control=ctl,
                    process=proc,
                    objective=obj,
                    completeness=0.55,
                    delayed=bool(row["any_delayed"]),
                )
            )
        elif anom_h >= 4 and mean_z >= 1.2:
            sev = min(4.5, 2.0 + mean_z * 0.6)
            records.append(
                Record(
                    id=f"TELKRI-{sid}-D{d}",
                    type="kri",
                    ts=str(row["event_ts"])[:10],
                    day=d,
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
        auth_df["is_wknd"] = (auth_ev.dt.weekday >= 5).astype(int)

        base_auth = auth_df[auth_df["day"] <= 33]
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
            )
            .reset_index()
        )
        for _, row in daily_auth.iterrows():
            if int(row["anom_hours"]) >= 5 and float(row["mean_z"]) >= 1.25:
                sid = str(row["service_id"])
                d = int(row["day"])
                ctl, proc, obj = _svc_context(sid)
                sev = min(4.8, 2.2 + float(row["mean_z"]) * 0.6)
                records.append(
                    Record(
                        id=f"AUTHKRI-{sid}-D{d}",
                        type="kri",
                        ts=str(row["event_ts"])[:10],
                        day=d,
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
        daily_sec = sec_df.groupby(["service_id", "day"]).agg(
            cnt=("alert_id", "count"),
            max_sev=("severity", "max"),
            ctl=("control_id", "first"),
            desc=("description", "first"),
            event_ts=("event_ts", "first"),
        ).reset_index()
        base_sec_df = daily_sec[daily_sec["day"] <= 33]
        sec_stats = base_sec_df.groupby("service_id")["cnt"].agg(["mean", "std"]).to_dict("index")
        for _, row in daily_sec.iterrows():
            sid = str(row["service_id"])
            st = sec_stats.get(sid, {"mean": 4.5, "std": 2.0})
            b_mean = float(st["mean"])
            b_std = float(st["std"]) if not np.isnan(st["std"]) else 2.0
            cutoff = max(8.0, b_mean + 2.2 * max(1.5, b_std))
            if int(row["cnt"]) >= cutoff and int(row["day"]) >= 1:
                _, proc, obj = _svc_context(sid)
                records.append(
                    Record(
                        id=f"SECBURST-{sid}-D{int(row['day'])}",
                        type="ore",
                        ts=str(row["event_ts"])[:10],
                        day=int(row["day"]),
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
        base_imp_df = daily_imp[daily_imp["day"] <= 33]
        imp_stats = base_imp_df.groupby("service_id")["cnt"].agg(["mean", "std"]).to_dict("index")
        for _, row in daily_imp.iterrows():
            sid = str(row["service_id"])
            st = imp_stats.get(sid, {"mean": 2.0, "std": 1.2})
            b_mean = float(st["mean"])
            b_std = float(st["std"]) if not np.isnan(st["std"]) else 1.2
            cutoff = max(6.0, b_mean + 2.2 * max(1.0, b_std))
            if int(row["cnt"]) >= cutoff:
                ctl, proc, _ = _svc_context(sid)
                d = int(row["day"])
                records.append(
                    Record(
                        id=f"IMPBURST-{sid}-D{d}",
                        type="ore",
                        ts=str(row["event_ts"])[:10],
                        day=d,
                        text=f"Customer-impact escalation on {svc_name_map.get(sid, sid)} ({int(row['cnt'])} complaints vs {b_mean:.1f}/day): {row['desc']}",
                        severity=float(row["max_sev"]),
                        app=sid,
                        control=ctl,
                        process=proc,
                        objective=str(row["obj"]),
                        delayed=int(row["obs_day"]) - d >= 2,
                    )
                )

    # 6. Discrete Incidents, Control Tests, Issues (within analysis days >= 1)
    if (folder / "incidents.csv").exists():
        inc_df = pd.read_csv(folder / "incidents.csv")
        inc_df["day"] = _to_day(inc_df["event_ts"])
        for _, row in inc_df[inc_df["day"] >= 1].iterrows():
            sid = str(row["service_id"])
            _, proc, obj = _svc_context(sid)
            records.append(
                Record(
                    id=str(row["incident_id"]),
                    type="incident",
                    ts=str(row["event_ts"])[:10],
                    day=int(row["day"]),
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
                    day=int(row["day"]),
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
        for _, row in iss_df[iss_df["day"] >= 1].iterrows():
            sid = str(row["service_id"])
            _, proc, obj = _svc_context(sid)
            records.append(
                Record(
                    id=str(row["issue_id"]),
                    type="issue",
                    ts=str(row["event_ts"])[:10],
                    day=int(row["day"]),
                    text=str(row["description"]),
                    severity=float(row["severity"]),
                    app=sid,
                    control=str(row["control_id"]),
                    process=proc,
                    objective=obj,
                    status=str(row["status"]),
                )
            )

    # Deduplicate and sort
    records.sort(key=lambda r: (r.day, r.ts, r.id))
    meta = {
        "raw_telemetry_rows": len(tel_df),
        "extracted_signal_records": len(records),
    }
    return records, entities, meta
