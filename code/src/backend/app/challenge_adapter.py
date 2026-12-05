"""Multi-CSV challenge dataset adapter with diurnal baseline learning.

Reads a challenge folder (e.g., data/datasets/main or an uploaded set of CSVs) without reading
_eval_only files, learns per-(service, hour, weekday) quiet-baseline distributions from the data
itself, and extracts multi-domain deviation signals + discrete operational events.

No tuning constant lives in this module: every cutoff, weight and floor comes from
config/signal_extraction.yaml (see `load_signal_config`). The baseline window is derived from the
uploaded timeline's own length, so shorter or longer uploads are handled without code changes.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import load_signal_config
from .schemas import EntityMetadata, Record


CHALLENGE_CORE_FILES = {"services.csv", "relationships.csv", "service_telemetry.csv", "incidents.csv"}


def is_challenge_folder(path: Path) -> bool:
    return path.is_dir() and all((path / f).exists() for f in CHALLENGE_CORE_FILES)


def baseline_end_day(span_days: int, cfg: dict[str, Any]) -> int:
    """Last day (1-based) of the learned quiet baseline for a timeline of `span_days` days."""
    b = cfg.get("baseline", {})
    by_fraction = int(span_days * float(b.get("max_fraction", 0.4)))
    end = min(int(b.get("days", 33)), by_fraction)
    return max(int(b.get("min_days", 3)), end)


def load_challenge_folder(
    folder: Path, signal_cfg: dict[str, Any] | None = None
) -> tuple[list[Record], list[EntityMetadata], dict[str, Any]]:
    """Transform a multi-CSV challenge folder into EntityMetadata + canonical Records."""
    cfg = signal_cfg if signal_cfg is not None else load_signal_config()
    tcfg, acfg = cfg.get("telemetry", {}), cfg.get("authorization", {})
    scfg, icfg = cfg.get("security_alerts", {}), cfg.get("customer_impact", {})
    ccfg, dcfg = cfg.get("control_tests", {}), cfg.get("delay", {})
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
            # Keep every declared reference relationship as a typed edge (ISS-07)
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
                extra={"description": str(row["description"])} if pd.notna(row.get("description")) else {},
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
    for src in sorted(set(other_rels) - known_ids):
        entities.append(EntityMetadata(id=src, type="entity", name=src, relations=list(other_rels[src])))

    # Determine Day-0 anchor from service_telemetry.csv
    tel_df = pd.read_csv(folder / "service_telemetry.csv")
    tel_ev = pd.to_datetime(tel_df["event_ts"], utc=True)
    day0 = tel_ev.min().normalize()
    span_days = int((tel_ev.max().normalize() - day0).days) + 1
    base_end = baseline_end_day(span_days, cfg)

    def _to_day(ts_series: pd.Series) -> pd.Series:
        dt = pd.to_datetime(ts_series, utc=True)
        return ((dt.dt.normalize() - day0).dt.days + 1).astype(int)

    def _obs_col(df: pd.DataFrame) -> pd.Series:
        col = "observed_ts" if "observed_ts" in df.columns else "event_ts"
        return _to_day(df[col])

    def _timing(event_day: int, obs_day: int) -> dict[str, Any]:
        release = max(int(event_day), int(obs_day))
        return {
            "day": release,
            "delayed": release > int(event_day),
            "extra": {"event_day": int(event_day), "observed_day": release},
        }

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

    base_tel = tel_df[tel_df["day"] <= base_end]
    lat_stats = base_tel.groupby(["service_id", "hour", "is_wknd"])["latency_ms"].agg(["mean", "std"]).reset_index()
    err_stats = base_tel.groupby(["service_id", "hour", "is_wknd"])["error_rate"].agg(["mean", "std"]).reset_index()
    tel_merged = tel_df.merge(lat_stats, on=["service_id", "hour", "is_wknd"], how="left")
    tel_merged = tel_merged.merge(err_stats, on=["service_id", "hour", "is_wknd"], how="left", suffixes=("_lat", "_err"))
    tel_merged["z_lat"] = (tel_merged["latency_ms"] - tel_merged["mean_lat"]) / tel_merged["std_lat"].clip(
        lower=float(tcfg.get("latency_std_floor", 2.0))
    )
    tel_merged["z_err"] = (tel_merged["error_rate"] - tel_merged["mean_err"]) / tel_merged["std_err"].clip(
        lower=float(tcfg.get("error_std_floor", 0.0005))
    )
    tel_merged["z_comb"] = float(tcfg.get("latency_weight", 0.55)) * tel_merged["z_lat"] + float(
        tcfg.get("error_weight", 0.45)
    ) * tel_merged["z_err"]
    tel_anom_z = float(tcfg.get("anomaly_z", 1.8))

    # Daily aggregate per service: emit a KRI signal when enough hours in a day sit far above the learned baseline
    daily_tel = (
        tel_merged.groupby(["service_id", "day"])
        .agg(
            anom_hours=("z_comb", lambda x: int((x >= tel_anom_z).sum())),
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
        if int(row["hour_count"]) < int(tcfg.get("gap_min_hours", 20)):
            records.append(
                Record(
                    id=f"TELGAP-{sid}-D{d}",
                    type="issue",
                    ts=str(row["event_ts"])[:10],
                    **timing,
                    text=f"Telemetry collection gap on {svc_name_map.get(sid, sid)}: only {int(row['hour_count'])}/24 hourly samples collected",
                    severity=float(tcfg.get("gap_severity", 2.0)),
                    app=sid,
                    control=ctl,
                    process=proc,
                    objective=obj,
                    completeness=float(tcfg.get("gap_completeness", 0.55)),
                )
            )
        elif d > base_end and anom_h >= int(tcfg.get("min_anomalous_hours", 4)) and mean_z >= float(tcfg.get("min_mean_z", 1.2)):
            sev = min(
                float(tcfg.get("severity_cap", 4.5)),
                float(tcfg.get("severity_base", 2.0)) + mean_z * float(tcfg.get("severity_slope", 0.6)),
            )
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

        base_auth = auth_df[auth_df["day"] <= base_end]
        sd_stats = base_auth.groupby(["service_id", "hour", "is_wknd"])["soft_decline_rate"].agg(["mean", "std"]).reset_index()
        to_stats = base_auth.groupby(["service_id", "hour", "is_wknd"])["timeout_rate"].agg(["mean", "std"]).reset_index()
        am = auth_df.merge(sd_stats, on=["service_id", "hour", "is_wknd"], how="left")
        am = am.merge(to_stats, on=["service_id", "hour", "is_wknd"], how="left", suffixes=("_sd", "_to"))
        am["z_sd"] = (am["soft_decline_rate"] - am["mean_sd"]) / am["std_sd"].clip(
            lower=float(acfg.get("soft_decline_std_floor", 0.001))
        )
        am["z_to"] = (am["timeout_rate"] - am["mean_to"]) / am["std_to"].clip(lower=float(acfg.get("timeout_std_floor", 0.0004)))
        am["z_auth"] = float(acfg.get("soft_decline_weight", 0.5)) * am["z_sd"] + float(acfg.get("timeout_weight", 0.5)) * am["z_to"]
        auth_anom_z = float(acfg.get("anomaly_z", 1.8))

        daily_auth = (
            am.groupby(["service_id", "day"])
            .agg(
                anom_hours=("z_auth", lambda x: int((x >= auth_anom_z).sum())),
                mean_z=("z_auth", "mean"),
                mean_sd=("soft_decline_rate", "mean"),
                event_ts=("event_ts", "first"),
                obs_day=("obs_day", "max"),
            )
            .reset_index()
        )
        for _, row in daily_auth.iterrows():
            if int(row["day"]) > base_end and int(row["anom_hours"]) >= int(acfg.get("min_anomalous_hours", 5)) and float(row["mean_z"]) >= float(
                acfg.get("min_mean_z", 1.25)
            ):
                sid = str(row["service_id"])
                d = int(row["day"])
                ctl, proc, obj = _svc_context(sid)
                sev = min(
                    float(acfg.get("severity_cap", 4.8)),
                    float(acfg.get("severity_base", 2.2)) + float(row["mean_z"]) * float(acfg.get("severity_slope", 0.6)),
                )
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

    # 4. Security / Fraud Alerts (daily bursts well above the learned per-service baseline)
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
        base_sec_df = daily_sec[daily_sec["day"] <= base_end]
        sec_stats = base_sec_df.groupby("service_id")["cnt"].agg(["mean", "std"]).to_dict("index")
        sec_fb_mean, sec_fb_std = float(scfg.get("fallback_mean", 4.5)), float(scfg.get("fallback_std", 2.0))
        for _, row in daily_sec.iterrows():
            sid = str(row["service_id"])
            st = sec_stats.get(sid, {"mean": sec_fb_mean, "std": sec_fb_std})
            b_mean = float(st["mean"])
            b_std = float(st["std"]) if not np.isnan(st["std"]) else sec_fb_std
            cutoff = max(
                float(scfg.get("min_count", 8)),
                b_mean + float(scfg.get("burst_std_multiplier", 2.2)) * max(float(scfg.get("std_floor", 1.5)), b_std),
            )
            if int(row["cnt"]) >= cutoff and int(row["day"]) > base_end:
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

    # 5. Customer Impact (lagging feed with delayed observed_ts -> bursts above the learned baseline)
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
        base_imp_df = daily_imp[daily_imp["day"] <= base_end]
        imp_stats = base_imp_df.groupby("service_id")["cnt"].agg(["mean", "std"]).to_dict("index")
        imp_fb_mean, imp_fb_std = float(icfg.get("fallback_mean", 2.0)), float(icfg.get("fallback_std", 1.2))
        for _, row in daily_imp.iterrows():
            sid = str(row["service_id"])
            st = imp_stats.get(sid, {"mean": imp_fb_mean, "std": imp_fb_std})
            b_mean = float(st["mean"])
            b_std = float(st["std"]) if not np.isnan(st["std"]) else imp_fb_std
            cutoff = max(
                float(icfg.get("min_count", 6)),
                b_mean + float(icfg.get("burst_std_multiplier", 2.2)) * max(float(icfg.get("std_floor", 1.0)), b_std),
            )
            if int(row["cnt"]) >= cutoff and int(row["day"]) > base_end:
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
            failed = res_str in {str(t).lower() for t in ccfg.get("failed_tokens", ["failed"])}
            # Failed tests are adverse evidence; passing re-tests act as contradiction signals downstream
            records.append(
                Record(
                    id=str(row["test_id"]),
                    type="control_failure",
                    ts=str(row["event_ts"])[:10],
                    **_timing(int(row["day"]), int(row["obs_day"])),
                    text=str(row["notes"]),
                    severity=float(ccfg.get("failed_severity", 4.0)) if failed else float(ccfg.get("passed_severity", 1.0)),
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

    # Context events (ISS-17): changes/releases and business events are alternative explanations attached to entities.
    ent_by_id = {e.id: e for e in entities}
    for fname, id_col, kind_col, kind in (
        ("changes_releases.csv", "change_id", "change_type", "change"),
        ("business_events.csv", "event_id", "event_type", "business_event"),
    ):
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
            ent.extra.setdefault("context_events", []).append(
                {
                    "id": str(row[id_col]),
                    "kind": kind,
                    "label": label,
                    "day": max(int(row["_day"]), int(row["_obs"])),
                    "text": str(row.get("description") or "")[:200],
                }
            )

    # Deduplicate and sort
    records.sort(key=lambda r: (r.day, r.ts, r.id))
    meta = {
        "raw_telemetry_rows": len(tel_df),
        "extracted_signal_records": len(records),
        "timeline_days": span_days,
        "baseline_days": base_end,
    }
    return records, entities, meta
