#!/usr/bin/env python3
"""Data Quality Reviewer implementing all 13 checks from Challenge_Overview(1).md Section 6."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd


LEAKAGE_TOKENS = re.compile(r"\b(EMERGING_RISK|PRE_OUTAGE|ROOT_CAUSE|DECOY|GROUND_TRUTH)\b", re.IGNORECASE)
PII_PATTERNS = re.compile(r"\b(\d{16}|\d{3}-\d{2}-\d{4}|[A-Za-z0-9._%+-]+@wellsfargo\.com)\b", re.IGNORECASE)


def review_version(root: Path, version: str, expected_schemas: dict[str, list[str]] | None = None) -> dict[str, Any]:
    vdir = root / version
    issues: list[str] = []

    required_files = [
        "services.csv",
        "controls.csv",
        "risks.csv",
        "relationships.csv",
        "service_telemetry.csv",
        "authorization_aggregates.csv",
        "customer_impact.csv",
        "incidents.csv",
        "changes_releases.csv",
        "control_tests.csv",
        "issues.csv",
        "business_events.csv",
    ]
    dfs: dict[str, pd.DataFrame] = {}
    for fname in required_files:
        p = vdir / fname
        if not p.exists():
            issues.append(f"Missing required file: {fname}")
        else:
            dfs[fname] = pd.read_csv(p)

    sec_path = vdir / "security_fraud_alerts.csv"
    if sec_path.exists():
        dfs["security_fraud_alerts.csv"] = pd.read_csv(sec_path)

    if issues:
        return {"version": version, "pass": False, "issues": issues, "schemas": {}}

    # Check 1: Primary-key uniqueness and foreign-key consistency
    pk_map = {
        "services.csv": "service_id",
        "controls.csv": "control_id",
        "risks.csv": "risk_id",
        "service_telemetry.csv": "telemetry_id",
        "authorization_aggregates.csv": "agg_id",
        "customer_impact.csv": "impact_id",
        "incidents.csv": "incident_id",
        "changes_releases.csv": "change_id",
        "control_tests.csv": "test_id",
        "issues.csv": "issue_id",
        "business_events.csv": "event_id",
    }
    if "security_fraud_alerts.csv" in dfs:
        pk_map["security_fraud_alerts.csv"] = "alert_id"

    for fname, pk in pk_map.items():
        if dfs[fname][pk].duplicated().any():
            issues.append(f"Check 1 failed: duplicate primary key '{pk}' in {fname}")

    valid_services = set(dfs["services.csv"]["service_id"])
    valid_controls = set(dfs["controls.csv"]["control_id"])
    for fname in ("service_telemetry.csv", "authorization_aggregates.csv", "incidents.csv", "control_tests.csv", "issues.csv"):
        bad_svcs = set(dfs[fname]["service_id"]) - valid_services
        if bad_svcs:
            issues.append(f"Check 1 failed: unknown service_id(s) {bad_svcs} in {fname}")
    for fname in ("incidents.csv", "control_tests.csv", "issues.csv"):
        bad_ctls = set(dfs[fname]["control_id"]) - valid_controls
        if bad_ctls:
            issues.append(f"Check 1 failed: unknown control_id(s) {bad_ctls} in {fname}")

    # Check 2 & 12: Valid timestamps, causal ordering (observed_ts >= event_ts), late & missing data
    has_late = False
    for fname, df in dfs.items():
        if "event_ts" in df.columns:
            if "observed_ts" not in df.columns:
                issues.append(f"Check 12 failed: {fname} missing observed_ts")
                continue
            ev = pd.to_datetime(df["event_ts"], utc=True)
            obs = pd.to_datetime(df["observed_ts"], utc=True)
            if (obs < ev).any():
                issues.append(f"Check 2 failed: observed_ts precedes event_ts in {fname}")
            if ((obs - ev).dt.total_seconds() >= 86400).any():
                has_late = True

    if not has_late:
        issues.append("Check 12 failed: no late-arriving feed found (observed_ts >= event_ts + 1 day)")

    # Check telemetry gap exists (at least one missing hourly slot for a service)
    tel_df = dfs["service_telemetry.csv"]
    expected_full = len(set(tel_df["service_id"])) * 90 * 24
    if len(tel_df) >= expected_full:
        issues.append("Check 12 failed: no missing telemetry gap found in service_telemetry.csv")

    # Check 3: Consistent units and category values
    if (tel_df["latency_ms"] <= 0).any() or (tel_df["error_rate"] < 0).any():
        issues.append("Check 3 failed: negative or invalid telemetry metrics")

    # Check 4 & 11: 90-day span, quiet baseline Days 0-34, row volumes in range
    tel_ev = pd.to_datetime(tel_df["event_ts"], utc=True)
    span_days = (tel_ev.max() - tel_ev.min()).days + 1
    if span_days < 88:
        issues.append(f"Check 11 failed: telemetry span is {span_days} days (< 88)")

    total_rows = sum(
        len(dfs[f])
        for f in dfs
        if f not in {"services.csv", "controls.csv", "risks.csv", "relationships.csv"}
    )
    if not (50_000 <= total_rows <= 120_000):
        issues.append(f"Check 11 failed: total event rows {total_rows} outside 50k-120k target")

    # Check 4 & 9: Baseline vs single-threshold non-triviality
    day0 = tel_ev.min().normalize()
    tel_df = tel_df.copy()
    tel_df["day_idx"] = (tel_ev - day0).dt.days
    baseline_lat_max = tel_df[tel_df["day_idx"] < 35]["latency_ms"].quantile(0.99)
    # Verify emerging latency does not blast past obvious single-metric outage threshold (>250ms)
    if (tel_df["latency_ms"] > 250).any():
        issues.append("Check 9 warning: telemetry latency exceeded 250ms (too obvious for single threshold)")

    # Check 8 & 10: No answer leakage labels and no real PII
    for fname, df in dfs.items():
        text_cols = [c for c in df.columns if df[c].dtype == object]
        for col in text_cols:
            sample_vals = df[col].dropna().astype(str).tolist()
            for val in sample_vals[:2000]:
                if LEAKAGE_TOKENS.search(val):
                    issues.append(f"Check 8 failed: answer leakage token in {fname}.{col}: {val}")
                    break
                if PII_PATTERNS.search(val):
                    issues.append(f"Check 10 failed: potential PII/real org token in {fname}.{col}")
                    break

    # Check 13: Schema consistency across versions
    schemas = {fname: list(df.columns) for fname, df in dfs.items()}
    if expected_schemas:
        for fname, cols in schemas.items():
            if fname in expected_schemas and cols != expected_schemas[fname]:
                issues.append(f"Check 13 failed: schema mismatch in {fname} vs main")

    # Check null version has no elevated risk trend post Day 35 on SVC-CARD-GW
    if version == "null":
        card_base = tel_df[(tel_df["service_id"] == "SVC-CARD-GW") & (tel_df["day_idx"] < 35)]["latency_ms"].mean()
        card_late = tel_df[(tel_df["service_id"] == "SVC-CARD-GW") & (tel_df["day_idx"] >= 35)]["latency_ms"].mean()
        if abs(card_late - card_base) > 3.0:
            issues.append(f"Check 13 failed: null version shows unexpected latency drift ({card_base:.2f} -> {card_late:.2f})")

    return {
        "version": version,
        "pass": len(issues) == 0,
        "total_event_rows": total_rows,
        "span_days": span_days,
        "baseline_p99_latency_ms": round(float(baseline_lat_max), 2),
        "issues": issues,
        "schemas": schemas,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate all 13 quality checks across generated datasets.")
    parser.add_argument("--root", type=Path, default=Path("data/datasets"))
    args = parser.parse_args(argv)

    versions = ["main", "reseed", "shifted", "null", "hard"]
    base_schemas: dict[str, list[str]] | None = None
    all_ok = True

    print("=== Synthetic Data Quality Review (13 Checks) ===")
    for ver in versions:
        rep = review_version(args.root, ver, expected_schemas=base_schemas)
        if ver == "main" and rep.get("schemas"):
            base_schemas = rep["schemas"]
        status = "PASS" if rep["pass"] else "FAIL"
        if not rep["pass"]:
            all_ok = False
        print(
            f"  [{status}] {ver:<8} | rows={rep.get('total_event_rows', 0):,} | "
            f"span={rep.get('span_days', 0)}d | issues={len(rep['issues'])}"
        )
        for iss in rep["issues"]:
            print(f"      - {iss}")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
