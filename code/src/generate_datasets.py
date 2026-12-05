#!/usr/bin/env python3
"""Synthetic Multi-Domain Enterprise Risk Data Generator (UC04 Temporal Emergence).

Generates 5 reproducible dataset versions (main, reseed, shifted, null, hard) across
90 days (Days 0-89) plus pre-Day-0 historical context, following Challenge_Overview(1).md.
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np


BASE_DATE = datetime(2026, 1, 1, 0, 0, 0)  # Day 0 = 2026-01-01


@dataclass
class GeneratorConfig:
    version: str
    seed: int
    risk_present: bool
    risk_start_day: int | None
    risk_service: str | None
    signal_strength: float
    drop_domains: list[str]
    decoy_count: int


VERSION_PRESETS: dict[str, GeneratorConfig] = {
    "main": GeneratorConfig(
        version="main",
        seed=42,
        risk_present=True,
        risk_start_day=35,
        risk_service="SVC-CARD-GW",
        signal_strength=1.0,
        drop_domains=[],
        decoy_count=3,
    ),
    "reseed": GeneratorConfig(
        version="reseed",
        seed=2026,
        risk_present=True,
        risk_start_day=35,
        risk_service="SVC-CARD-GW",
        signal_strength=1.0,
        drop_domains=[],
        decoy_count=3,
    ),
    "shifted": GeneratorConfig(
        version="shifted",
        seed=42,
        risk_present=True,
        risk_start_day=49,  # 2 weeks later
        risk_service="SVC-PROC-ADP",  # shifted to downstream processor adapter
        signal_strength=1.0,
        drop_domains=[],
        decoy_count=3,
    ),
    "null": GeneratorConfig(
        version="null",
        seed=42,
        risk_present=False,
        risk_start_day=None,
        risk_service=None,
        signal_strength=0.0,
        drop_domains=[],
        decoy_count=3,
    ),
    "hard": GeneratorConfig(
        version="hard",
        seed=77,
        risk_present=True,
        risk_start_day=35,
        risk_service="SVC-CARD-GW",
        signal_strength=0.68,
        drop_domains=["security_fraud_alerts"],
        decoy_count=5,
    ),
}


SERVICES = [
    ("SVC-CARD-GW", "Card gateway", "application", "critical", "OBJ-AUTH"),
    ("SVC-PROC-ADP", "Processor adapter", "application", "critical", "OBJ-AUTH"),
    ("SVC-CARD-AUTH", "Card authorization", "process", "critical", "OBJ-AUTH"),
    ("SVC-TOK-VLT", "Token Vault Service", "application", "high", "OBJ-PROTECT"),
    ("SVC-FRAUD-ENG", "Fraud Scoring Engine", "application", "high", "OBJ-FRAUD"),
    ("SVC-ACH-CLR", "ACH Clearing Engine", "application", "high", "OBJ-SETTLE"),
    ("SVC-MOB-API", "Mobile Wallet API", "application", "medium", "OBJ-AVAIL"),
    ("SVC-WEB-CHK", "Web Checkout", "application", "medium", "OBJ-AVAIL"),
    ("SVC-TREAS-RPT", "Treasury Reporting", "application", "low", "OBJ-DETECT"),
    ("SVC-PORTAL-UI", "Merchant Portal UI", "application", "low", "OBJ-AVAIL"),
]

CONTROLS = [
    ("CTL-01", "ISO8583 Framing & Retry Guard", "SVC-CARD-GW", "preventive"),
    ("CTL-02", "Acquirer Circuit Breaker", "SVC-PROC-ADP", "preventive"),
    ("CTL-03", "Authorization Latency SLO Monitor", "SVC-CARD-AUTH", "detective"),
    ("CTL-04", "Token Cache Pool Watchdog", "SVC-TOK-VLT", "detective"),
    ("CTL-05", "Velocity & Anomaly Rule Set", "SVC-FRAUD-ENG", "preventive"),
    ("CTL-06", "Daily Ledger Reconciliation Check", "SVC-ACH-CLR", "detective"),
    ("CTL-07", "Mobile API Auto-Scaler", "SVC-MOB-API", "preventive"),
    ("CTL-08", "Checkout Rate Limiter", "SVC-WEB-CHK", "preventive"),
    ("CTL-09", "Telemetry Agent Heartbeat", "SVC-TREAS-RPT", "detective"),
    ("CTL-10", "Portal Session Timeout Guard", "SVC-PORTAL-UI", "preventive"),
    ("CTL-11", "HSM Key Rotation Verifier", "SVC-TOK-VLT", "detective"),
    ("CTL-12", "Cross-Region Failover Drill", "SVC-PROC-ADP", "corrective"),
]

RISKS_AND_OBJECTIVES = [
    ("OBJ-AUTH", "Authorize legitimate card payments reliably", "objective", "Completing legitimate customer payments"),
    ("OBJ-PROTECT", "Protect cardholder accounts and PAN tokens", "objective", "Safeguarding customer credentials and tokens"),
    ("OBJ-FRAUD", "Prevent fraudulent payment activity", "objective", "Blocking unauthorized transactions without false declines"),
    ("OBJ-SETTLE", "Accurate daily clearing and ledger settlement", "objective", "Reconciling batch settlement funds"),
    ("OBJ-AVAIL", "Maintain digital channel availability", "objective", "Sustaining 99.95% payment channel uptime"),
    ("OBJ-DETECT", "Detect operational degradation promptly", "objective", "Timely telemetry and incident observability"),
    ("RSK-CONTENTION", "Connection-pool & retry contention degradation", "risk", "Cascading timeout creep across payment routing"),
    ("RSK-FALSE-DEC", "Elevated false-decline rate on legitimate cards", "risk", "Customer checkout abandonment and revenue loss"),
    ("RSK-SETTLE-BRK", "Settlement reconciliation break", "risk", "Delayed clearing and ledger exceptions"),
    ("RSK-TELEM-GAP", "Observability pipeline telemetry gap", "risk", "Blind spots during batch ingestion"),
]

RELATIONSHIPS = [
    ("SVC-CARD-GW", "SVC-PROC-ADP", "depends_on"),
    ("SVC-CARD-GW", "SVC-CARD-AUTH", "serves"),
    ("SVC-PROC-ADP", "SVC-CARD-AUTH", "serves"),
    ("SVC-TOK-VLT", "SVC-CARD-AUTH", "serves"),
    ("SVC-FRAUD-ENG", "SVC-CARD-AUTH", "serves"),
    ("SVC-MOB-API", "SVC-CARD-GW", "depends_on"),
    ("SVC-WEB-CHK", "SVC-CARD-GW", "depends_on"),
    ("SVC-CARD-AUTH", "OBJ-AUTH", "supports_objective"),
    ("SVC-TOK-VLT", "OBJ-PROTECT", "supports_objective"),
    ("SVC-FRAUD-ENG", "OBJ-FRAUD", "supports_objective"),
    ("SVC-ACH-CLR", "OBJ-SETTLE", "supports_objective"),
    ("SVC-MOB-API", "OBJ-AVAIL", "supports_objective"),
    ("SVC-WEB-CHK", "OBJ-AVAIL", "supports_objective"),
    ("SVC-TREAS-RPT", "OBJ-DETECT", "supports_objective"),
    ("SVC-PORTAL-UI", "OBJ-AVAIL", "supports_objective"),
    ("CTL-01", "SVC-CARD-GW", "monitors"),
    ("CTL-02", "SVC-PROC-ADP", "monitors"),
    ("CTL-03", "SVC-CARD-AUTH", "monitors"),
    ("CTL-04", "SVC-TOK-VLT", "monitors"),
    ("CTL-05", "SVC-FRAUD-ENG", "monitors"),
    ("CTL-06", "SVC-ACH-CLR", "monitors"),
    ("CTL-07", "SVC-MOB-API", "monitors"),
    ("CTL-08", "SVC-WEB-CHK", "monitors"),
    ("CTL-09", "SVC-TREAS-RPT", "monitors"),
    ("CTL-10", "SVC-PORTAL-UI", "monitors"),
    ("CTL-11", "SVC-TOK-VLT", "monitors"),
    ("CTL-12", "SVC-PROC-ADP", "monitors"),
    ("RSK-CONTENTION", "SVC-CARD-GW", "threatens"),
    ("RSK-CONTENTION", "SVC-PROC-ADP", "threatens"),
    ("RSK-CONTENTION", "OBJ-AUTH", "impacts"),
    ("RSK-FALSE-DEC", "SVC-FRAUD-ENG", "threatens"),
    ("RSK-FALSE-DEC", "OBJ-AUTH", "impacts"),
    ("RSK-SETTLE-BRK", "SVC-ACH-CLR", "threatens"),
    ("RSK-SETTLE-BRK", "OBJ-SETTLE", "impacts"),
    ("RSK-TELEM-GAP", "SVC-TREAS-RPT", "threatens"),
    ("RSK-TELEM-GAP", "OBJ-DETECT", "impacts"),
    ("CTL-01", "RSK-CONTENTION", "mitigates"),
    ("CTL-02", "RSK-CONTENTION", "mitigates"),
    ("CTL-03", "RSK-CONTENTION", "mitigates"),
    ("CTL-05", "RSK-FALSE-DEC", "mitigates"),
    ("CTL-06", "RSK-SETTLE-BRK", "mitigates"),
    ("CTL-09", "RSK-TELEM-GAP", "mitigates"),
]


def _fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _diurnal_factor(hour: int, day_idx: int) -> float:
    weekday = (BASE_DATE + timedelta(days=day_idx)).weekday()
    is_weekend = weekday >= 5
    # Peak during business hours 09:00 - 18:00 UTC
    hour_curve = 0.65 + 0.55 * np.exp(-((hour - 14) ** 2) / 28.0)
    wknd_factor = 0.72 if is_weekend else 1.0
    dom = (BASE_DATE + timedelta(days=day_idx)).day
    month_end = 1.18 if dom >= 28 else 1.0
    return float(hour_curve * wknd_factor * month_end)


def _emergence_intensity(day: int, cfg: GeneratorConfig) -> float:
    """Gradual multi-week signal with a temporary recovery dip (Days +13..+15) and lagging tail."""
    if not cfg.risk_present or cfg.risk_start_day is None:
        return 0.0
    s = cfg.risk_start_day
    if day < s:
        return 0.0
    rel = day - s
    # Temporary recovery window (partial cache recycle / mitigation) around rel 13..15
    if 13 <= rel <= 15:
        return 0.18 * cfg.signal_strength
    if rel < 13:
        # Gradual ramp over first 2 weeks
        return min(0.75, 0.12 + 0.05 * rel) * cfg.signal_strength
    if rel <= 32:
        # Accelerating phase (Days 50-67)
        return min(1.0, 0.55 + 0.025 * (rel - 15)) * cfg.signal_strength
    # Tail phase (Days 67-89): operational pressure plateaus while lagging customer impact arrives
    return 0.80 * cfg.signal_strength


def generate_version(cfg: GeneratorConfig, out_root: Path) -> dict[str, Any]:
    rng = np.random.default_rng(cfg.seed)
    vdir = out_root / cfg.version
    vdir.mkdir(parents=True, exist_ok=True)

    # 1. Reference Data CSVs
    _write_csv(
        vdir / "services.csv",
        ["service_id", "name", "type", "criticality", "primary_objective_id"],
        [
            {"service_id": s[0], "name": s[1], "type": s[2], "criticality": s[3], "primary_objective_id": s[4]}
            for s in SERVICES
        ],
    )
    _write_csv(
        vdir / "controls.csv",
        ["control_id", "name", "service_id", "control_type"],
        [
            {"control_id": c[0], "name": c[1], "service_id": c[2], "control_type": c[3]}
            for c in CONTROLS
        ],
    )
    _write_csv(
        vdir / "risks.csv",
        ["risk_id", "name", "category", "description"],
        [
            {"risk_id": r[0], "name": r[1], "category": r[2], "description": r[3]}
            for r in RISKS_AND_OBJECTIVES
        ],
    )
    _write_csv(
        vdir / "relationships.csv",
        ["source_id", "target_id", "relation"],
        [{"source_id": rel[0], "target_id": rel[1], "relation": rel[2]} for rel in RELATIONSHIPS],
    )

    # Secondary coupled service for the emerging chain
    coupled_service = "SVC-PROC-ADP" if cfg.risk_service == "SVC-CARD-GW" else "SVC-CARD-GW"
    tel_services = [s[0] for s in SERVICES[:9]]  # 9 services * 90 * 24 - 12h gap = 19,428 rows

    # 2. Service Telemetry (Hourly, 90 days, ~17,280 rows with 12h telemetry gap decoy)
    telemetry_rows: list[dict[str, Any]] = []
    tel_id = 1
    for day in range(90):
        em = _emergence_intensity(day, cfg)
        for hour in range(24):
            ev_dt = BASE_DATE + timedelta(days=day, hours=hour)
            diurnal = _diurnal_factor(hour, day)
            for svc in tel_services:
                # Decoy 3: Telemetry collection gap on SVC-TREAS-RPT on Day 52 (hours 06..17)
                if svc == "SVC-TREAS-RPT" and day == 52 and 6 <= hour <= 17:
                    continue
                obs_delay_min = int(rng.integers(1, 6))
                # Backfill delay right after telemetry gap
                if svc == "SVC-TREAS-RPT" and day == 52 and hour >= 18:
                    obs_delay_min = 1440  # 1 day delayed backfill

                base_lat = 42.0 if svc in {"SVC-CARD-GW", "SVC-PROC-ADP", "SVC-CARD-AUTH"} else 55.0
                lat = base_lat * (0.85 + 0.3 * diurnal) + float(rng.normal(0, 3.5))
                err = 0.0018 * diurnal + abs(float(rng.normal(0, 0.0007)))
                cpu = 34.0 * diurnal + float(rng.normal(0, 3.0))
                avail = 99.98

                # Sub-threshold creep on target risk service (never trips single >150ms or >2% hard alert alone)
                if cfg.risk_present and svc in {cfg.risk_service, coupled_service} and em > 0:
                    factor = 1.0 if svc == cfg.risk_service else 0.55
                    # Peak contention during business hours
                    biz_amp = 1.35 if 10 <= hour <= 18 else 0.65
                    lat += 26.0 * em * factor * biz_amp + float(rng.normal(0, 2.5))
                    err += 0.0065 * em * factor * biz_amp
                    cpu += 14.0 * em * factor * biz_amp
                    if em > 0.7 and hour in {13, 14, 15}:
                        avail = round(max(99.65, 99.98 - 0.14 * em * factor), 3)

                # Decoy 1: Brief isolated latency spike on SVC-PORTAL-UI? Portal isn't in tel_services, let's put isolated spike on SVC-ACH-CLR Day 21 hour 14
                if svc == "SVC-ACH-CLR" and day == 21 and 14 <= hour <= 15:
                    lat += 85.0
                    err += 0.015
                    avail = 99.45

                telemetry_rows.append(
                    {
                        "telemetry_id": f"TEL-{tel_id:06d}",
                        "service_id": svc,
                        "event_ts": _fmt_ts(ev_dt),
                        "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=obs_delay_min)),
                        "latency_ms": round(max(12.0, lat), 2),
                        "error_rate": round(min(0.05, max(0.0002, err)), 5),
                        "cpu_pct": round(min(94.0, max(10.0, cpu)), 2),
                        "availability_pct": avail,
                    }
                )
                tel_id += 1
    _write_csv(
        vdir / "service_telemetry.csv",
        ["telemetry_id", "service_id", "event_ts", "observed_ts", "latency_ms", "error_rate", "cpu_pct", "availability_pct"],
        telemetry_rows,
    )

    # 3. Authorization / Transaction Aggregates (Hourly x 4 segments x 90 days = 34,560 rows? Wait: 4 * 90 * 24 = 8,640; let's use 4 channels x 4 regions = 16 segments -> 16 * 90 * 24 = 34,560 rows!)
    channels_regions = [
        ("Card-POS", "NA", "SVC-CARD-GW"),
        ("Card-POS", "EU", "SVC-CARD-GW"),
        ("Card-CNP", "NA", "SVC-CARD-GW"),
        ("Card-CNP", "EU", "SVC-CARD-GW"),
        ("Card-Token", "NA", "SVC-TOK-VLT"),
        ("Card-Token", "EU", "SVC-TOK-VLT"),
        ("Wallet-Pay", "NA", "SVC-MOB-API"),
        ("Wallet-Pay", "APAC", "SVC-MOB-API"),
        ("Web-Card", "NA", "SVC-WEB-CHK"),
        ("Web-Card", "EU", "SVC-WEB-CHK"),
        ("Auth-Core", "NA", "SVC-CARD-AUTH"),
        ("Auth-Core", "EU", "SVC-CARD-AUTH"),
        ("Proc-Route", "NA", "SVC-PROC-ADP"),
        ("Proc-Route", "EU", "SVC-PROC-ADP"),
        ("ACH-Batch", "NA", "SVC-ACH-CLR"),
        ("ACH-Batch", "EU", "SVC-ACH-CLR"),
    ]
    auth_rows: list[dict[str, Any]] = []
    auth_id = 1
    for day in range(90):
        em = _emergence_intensity(day, cfg)
        for hour in range(24):
            ev_dt = BASE_DATE + timedelta(days=day, hours=hour)
            diurnal = _diurnal_factor(hour, day)
            for chan, reg, svc in channels_regions:
                tx_vol = int(max(80, 1200 * diurnal + rng.normal(0, 60)))
                soft_dec = 0.009 + abs(float(rng.normal(0, 0.0015)))
                timeout_r = 0.0012 + abs(float(rng.normal(0, 0.0004)))
                avg_ms = 68.0 * (0.9 + 0.2 * diurnal) + float(rng.normal(0, 4.0))

                # Decoy 2: Business promo campaign on Days 41-43 lifts volume 1.75x on Wallet-Pay & Web-Card without error degradation
                if 41 <= day <= 43 and svc in {"SVC-MOB-API", "SVC-WEB-CHK"}:
                    tx_vol = int(tx_vol * 1.75)

                # Gradual sub-threshold authorization creep on target risk path
                if cfg.risk_present and svc in {cfg.risk_service, coupled_service, "SVC-CARD-AUTH"} and em > 0:
                    amp = 1.0 if svc == cfg.risk_service else 0.7
                    biz_amp = 1.3 if 10 <= hour <= 18 else 0.7
                    soft_dec += 0.011 * em * amp * biz_amp
                    timeout_r += 0.0045 * em * amp * biz_amp
                    avg_ms += 24.0 * em * amp * biz_amp

                auth_rows.append(
                    {
                        "agg_id": f"AUTH-{auth_id:06d}",
                        "service_id": svc,
                        "channel": chan,
                        "region": reg,
                        "event_ts": _fmt_ts(ev_dt),
                        "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=int(rng.integers(5, 25)))),
                        "tx_count": tx_vol,
                        "soft_decline_rate": round(min(0.08, soft_dec), 5),
                        "timeout_rate": round(min(0.04, timeout_r), 5),
                        "avg_auth_ms": round(max(25.0, avg_ms), 2),
                    }
                )
                auth_id += 1
    _write_csv(
        vdir / "authorization_aggregates.csv",
        ["agg_id", "service_id", "channel", "region", "event_ts", "observed_ts", "tx_count", "soft_decline_rate", "timeout_rate", "avg_auth_ms"],
        auth_rows,
    )

    # 4. Security / Fraud Alerts (Background ~24/day = ~2,200 rows; omitted in 'hard' if dropped)
    alert_rows: list[dict[str, Any]] = []
    if "security_fraud_alerts" not in cfg.drop_domains:
        alert_id = 1
        alert_types = [
            ("retry_token_mismatch", "SVC-CARD-GW", "CTL-01", "Repeated authorization retry token state mismatch"),
            ("velocity_soft_challenge", "SVC-FRAUD-ENG", "CTL-05", "Velocity rule soft challenge issued on card channel"),
            ("tls_handshake_renegotiation", "SVC-PROC-ADP", "CTL-02", "Upstream acquirer TLS session renegotiation count elevated"),
            ("geo_mismatch_notice", "SVC-WEB-CHK", "CTL-08", "Session geolocation header mismatch logged"),
            ("token_lookup_jitter", "SVC-TOK-VLT", "CTL-04", "Token lookup signature cache miss notice"),
        ]
        for day in range(90):
            em = _emergence_intensity(day, cfg)
            base_count = int(rng.integers(20, 27))
            for _ in range(base_count):
                atype, svc, ctl, desc = alert_types[int(rng.integers(0, len(alert_types)))]
                hour = int(rng.integers(0, 24))
                ev_dt = BASE_DATE + timedelta(days=day, hours=hour, minutes=int(rng.integers(0, 60)))
                sev = int(rng.choice([1, 2, 2, 3], p=[0.4, 0.35, 0.15, 0.1]))
                alert_rows.append(
                    {
                        "alert_id": f"SEC-{alert_id:05d}",
                        "service_id": svc,
                        "control_id": ctl,
                        "alert_type": atype,
                        "severity": sev,
                        "event_ts": _fmt_ts(ev_dt),
                        "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=int(rng.integers(10, 90)))),
                        "description": desc,
                    }
                )
                alert_id += 1

            # Emerging extra low/medium alerts on target service + Fraud Engine
            if cfg.risk_present and em > 0.25:
                extra_n = int(rng.integers(2, 6) * em)
                for _ in range(extra_n):
                    hour = int(rng.integers(10, 19))
                    ev_dt = BASE_DATE + timedelta(days=day, hours=hour, minutes=int(rng.integers(0, 60)))
                    tgt = cfg.risk_service if rng.random() < 0.7 else "SVC-FRAUD-ENG"
                    ctl = "CTL-01" if tgt == "SVC-CARD-GW" else ("CTL-02" if tgt == "SVC-PROC-ADP" else "CTL-05")
                    alert_rows.append(
                        {
                            "alert_id": f"SEC-{alert_id:05d}",
                            "service_id": tgt,
                            "control_id": ctl,
                            "alert_type": "retry_token_mismatch",
                            "severity": 3 if em > 0.6 else 2,
                            "event_ts": _fmt_ts(ev_dt),
                            "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=int(rng.integers(15, 120)))),
                            "description": "Elevated duplicate retry framing and soft-decline challenge correlation",
                        }
                    )
                    alert_id += 1
        _write_csv(
            vdir / "security_fraud_alerts.csv",
            ["alert_id", "service_id", "control_id", "alert_type", "severity", "event_ts", "observed_ts", "description"],
            alert_rows,
        )

    # 5. Customer-Impact Records (~8-12/day = ~850 rows, with lagging observed_ts 1-4 days late!)
    impact_rows: list[dict[str, Any]] = []
    imp_id = 1
    categories = [
        ("soft_decline_complaint", "SVC-CARD-GW", "OBJ-AUTH", "Customer reported legitimate card declined at checkout"),
        ("checkout_timeout_support", "SVC-WEB-CHK", "OBJ-AVAIL", "Support contact for slow checkout confirmation screen"),
        ("wallet_retry_abandonment", "SVC-MOB-API", "OBJ-AVAIL", "Mobile wallet payment abandoned after retry prompt"),
        ("statement_delay_ticket", "SVC-ACH-CLR", "OBJ-SETTLE", "Merchant inquiry on daily settlement posting delay"),
    ]
    for day in range(90):
        em = _emergence_intensity(day, cfg)
        base_n = int(rng.integers(6, 11))
        for _ in range(base_n):
            cat, svc, obj, desc = categories[int(rng.integers(0, len(categories)))]
            ev_dt = BASE_DATE + timedelta(days=day, hours=int(rng.integers(8, 22)), minutes=int(rng.integers(0, 60)))
            delay_days = int(rng.integers(1, 4))  # Lagging customer-impact feed!
            impact_rows.append(
                {
                    "impact_id": f"IMP-{imp_id:05d}",
                    "service_id": svc,
                    "objective_id": obj,
                    "category": cat,
                    "severity": int(rng.choice([1, 2, 3], p=[0.5, 0.35, 0.15])),
                    "event_ts": _fmt_ts(ev_dt),
                    "observed_ts": _fmt_ts(ev_dt + timedelta(days=delay_days)),
                    "description": desc,
                }
            )
            imp_id += 1

        # Lagging tail impact on Days 55-89
        if cfg.risk_present and cfg.risk_start_day is not None and day >= cfg.risk_start_day + 16:
            extra_imp = int(rng.integers(3, 8) * max(0.5, em))
            for _ in range(extra_imp):
                ev_dt = BASE_DATE + timedelta(days=day, hours=int(rng.integers(9, 21)), minutes=int(rng.integers(0, 60)))
                delay_days = int(rng.integers(2, 5))
                impact_rows.append(
                    {
                        "impact_id": f"IMP-{imp_id:05d}",
                        "service_id": cfg.risk_service or "SVC-CARD-GW",
                        "objective_id": "OBJ-AUTH",
                        "category": "legitimate_card_decline_chargeback",
                        "severity": 4 if day >= (cfg.risk_start_day + 28) else 3,
                        "event_ts": _fmt_ts(ev_dt),
                        "observed_ts": _fmt_ts(ev_dt + timedelta(days=delay_days)),
                        "description": "Merchant escalated legitimate card payment failure and retry abandonment",
                    }
                )
                imp_id += 1
    _write_csv(
        vdir / "customer_impact.csv",
        ["impact_id", "service_id", "objective_id", "category", "severity", "event_ts", "observed_ts", "description"],
        impact_rows,
    )

    # 6. Incidents (20-40 rows)
    incident_rows: list[dict[str, Any]] = []
    inc_id = 1
    # Background unrelated minor incidents
    noise_svcs = ["SVC-PORTAL-UI", "SVC-MOB-API", "SVC-WEB-CHK", "SVC-TREAS-RPT", "SVC-ACH-CLR"]
    for d in sorted(rng.choice(range(2, 88), size=20, replace=False)):
        svc = noise_svcs[int(rng.integers(0, len(noise_svcs)))]
        ev_dt = BASE_DATE + timedelta(days=int(d), hours=int(rng.integers(1, 22)))
        incident_rows.append(
            {
                "incident_id": f"INC-{inc_id:04d}",
                "service_id": svc,
                "control_id": "CTL-10" if svc == "SVC-PORTAL-UI" else "CTL-07",
                "severity": int(rng.choice([2, 2, 3])),
                "status": "resolved",
                "event_ts": _fmt_ts(ev_dt),
                "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=25)),
                "duration_min": int(rng.integers(10, 45)),
                "description": f"Transient worker restart and queue drain on {svc}",
            }
        )
        inc_id += 1

    # Decoy 1: Severe isolated incident on SVC-ACH-CLR on Day 21 (present in ALL versions including null)
    ev_decoy = BASE_DATE + timedelta(days=21, hours=14)
    incident_rows.append(
        {
            "incident_id": f"INC-{inc_id:04d}",
            "service_id": "SVC-ACH-CLR",
            "control_id": "CTL-06",
            "severity": 5,
            "status": "resolved",
            "event_ts": _fmt_ts(ev_decoy),
            "observed_ts": _fmt_ts(ev_decoy + timedelta(minutes=15)),
            "duration_min": 65,
            "description": "Isolated batch file mount failure on ACH Clearing Engine resolved via standby mount",
        }
    )
    inc_id += 1

    # Extra decoys in 'hard'
    if cfg.decoy_count > 3:
        for extra_d in (27, 46):
            ev_ex = BASE_DATE + timedelta(days=extra_d, hours=11)
            incident_rows.append(
                {
                    "incident_id": f"INC-{inc_id:04d}",
                    "service_id": "SVC-WEB-CHK",
                    "control_id": "CTL-08",
                    "severity": 4,
                    "status": "resolved",
                    "event_ts": _fmt_ts(ev_ex),
                    "observed_ts": _fmt_ts(ev_ex + timedelta(minutes=20)),
                    "duration_min": 35,
                    "description": "CDN edge cache invalidation spike on Web Checkout resolved without payment impact",
                }
            )
            inc_id += 1

    # Emerging risk incidents (gradual escalation across target service & coupled service)
    if cfg.risk_present and cfg.risk_start_day is not None:
        s = cfg.risk_start_day
        em_schedule = [
            (s + 3, cfg.risk_service, "CTL-01" if cfg.risk_service == "SVC-CARD-GW" else "CTL-02", 2, "open", "Intermittent ISO8583 socket pool saturation during peak authorization window"),
            (s + 8, coupled_service, "CTL-02" if coupled_service == "SVC-PROC-ADP" else "CTL-01", 3, "investigating", "Upstream retry burst causing connection backlog on processor link"),
            (s + 14, cfg.risk_service, "CTL-01" if cfg.risk_service == "SVC-CARD-GW" else "CTL-02", 2, "mitigated", "Temporary connection pool flush reduced queue depth temporarily"),
            (s + 21, cfg.risk_service, "CTL-01" if cfg.risk_service == "SVC-CARD-GW" else "CTL-02", 4, "open", "Recurring card authorization contention and issuer soft-decline escalation"),
            (s + 27, "SVC-CARD-AUTH", "CTL-03", 4, "open", "Card authorization latency SLO degradation impacting legitimate payment approvals"),
        ]
        for day_off, svc, ctl, sev, st, desc in em_schedule:
            if day_off < 90:
                ev_dt = BASE_DATE + timedelta(days=day_off, hours=14, minutes=20)
                incident_rows.append(
                    {
                        "incident_id": f"INC-{inc_id:04d}",
                        "service_id": svc,
                        "control_id": ctl,
                        "severity": sev,
                        "status": st,
                        "event_ts": _fmt_ts(ev_dt),
                        "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=30)),
                        "duration_min": int(25 + sev * 15),
                        "description": desc,
                    }
                )
                inc_id += 1

    _write_csv(
        vdir / "incidents.csv",
        ["incident_id", "service_id", "control_id", "severity", "status", "event_ts", "observed_ts", "duration_min", "description"],
        incident_rows,
    )

    # 7. Changes & Releases (60-120 rows, starting 2 weeks before Day 0)
    change_rows: list[dict[str, Any]] = []
    for cid in range(1, 82):
        day_off = int(rng.integers(-14, 88))
        svc = SERVICES[int(rng.integers(0, len(SERVICES)))][0]
        ev_dt = BASE_DATE + timedelta(days=day_off, hours=int(rng.integers(2, 8)))
        if cfg.risk_present and cfg.risk_start_day is not None and cid == 42:
            day_off = cfg.risk_start_day - 2
            svc = cfg.risk_service or "SVC-CARD-GW"
            ev_dt = BASE_DATE + timedelta(days=day_off, hours=4)
            desc = "Routine connection-pool tuning and retry backoff config release"
        else:
            desc = f"Standard maintenance patch and dependency update for {svc}"
        change_rows.append(
            {
                "change_id": f"CHG-{cid:04d}",
                "service_id": svc,
                "change_type": str(rng.choice(["config", "release", "patch"])),
                "risk_level": str(rng.choice(["low", "low", "medium"])),
                "event_ts": _fmt_ts(ev_dt),
                "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=10)),
                "description": desc,
            }
        )
    _write_csv(
        vdir / "changes_releases.csv",
        ["change_id", "service_id", "change_type", "risk_level", "event_ts", "observed_ts", "description"],
        change_rows,
    )

    # 8. Control Tests (15-30 rows, spanning 3 quarters pre-Day-0 through Day 85)
    ctl_rows: list[dict[str, Any]] = []
    tid = 1
    for q_day in (-240, -180, -120, -60, -15, 10, 22, 32):
        ctl = CONTROLS[tid % len(CONTROLS)]
        ev_dt = BASE_DATE + timedelta(days=q_day, hours=10)
        ctl_rows.append(
            {
                "test_id": f"CTLT-{tid:04d}",
                "control_id": ctl[0],
                "service_id": ctl[2],
                "result": "passed",
                "event_ts": _fmt_ts(ev_dt),
                "observed_ts": _fmt_ts(ev_dt + timedelta(hours=2)),
                "notes": f"Scheduled control effectiveness verification for {ctl[1]} passed",
            }
        )
        tid += 1

    # Add post-Day-35 control tests including both failure AND contradictory passing re-test
    post_days = [38, 45, 50, 56, 62, 70, 78, 84]
    for idx_d, d in enumerate(post_days):
        ev_dt = BASE_DATE + timedelta(days=d, hours=11)
        if cfg.risk_present and cfg.risk_start_day is not None and d in {cfg.risk_start_day + 10, cfg.risk_start_day + 21}:
            # Partial fail on target control
            ctl_id = "CTL-01" if cfg.risk_service == "SVC-CARD-GW" else "CTL-02"
            ctl_rows.append(
                {
                    "test_id": f"CTLT-{tid:04d}",
                    "control_id": ctl_id,
                    "service_id": cfg.risk_service,
                    "result": "failed",
                    "event_ts": _fmt_ts(ev_dt),
                    "observed_ts": _fmt_ts(ev_dt + timedelta(hours=4)),
                    "notes": f"Retry guard threshold exception observed under peak concurrency on {cfg.risk_service}",
                }
            )
        elif cfg.risk_present and cfg.risk_start_day is not None and d == cfg.risk_start_day + 15:
            # Contradictory passing re-test during temporary recovery window!
            ctl_id = "CTL-01" if cfg.risk_service == "SVC-CARD-GW" else "CTL-02"
            ctl_rows.append(
                {
                    "test_id": f"CTLT-{tid:04d}",
                    "control_id": ctl_id,
                    "service_id": cfg.risk_service,
                    "result": "passed",
                    "event_ts": _fmt_ts(ev_dt),
                    "observed_ts": _fmt_ts(ev_dt + timedelta(hours=3)),
                    "notes": f"Re-test passed during off-peak window following pool flush on {cfg.risk_service}",
                }
            )
        else:
            ctl = CONTROLS[idx_d % len(CONTROLS)]
            ctl_rows.append(
                {
                    "test_id": f"CTLT-{tid:04d}",
                    "control_id": ctl[0],
                    "service_id": ctl[2],
                    "result": "passed",
                    "event_ts": _fmt_ts(ev_dt),
                    "observed_ts": _fmt_ts(ev_dt + timedelta(hours=2)),
                    "notes": f"Routine periodic test on {ctl[1]} passed",
                }
            )
        tid += 1
    _write_csv(
        vdir / "control_tests.csv",
        ["test_id", "control_id", "service_id", "result", "event_ts", "observed_ts", "notes"],
        ctl_rows,
    )

    # 9. Known Issues (15-25 rows, starting 3-12 months pre-Day-0)
    issue_rows: list[dict[str, Any]] = []
    for iid in range(1, 19):
        if iid <= 10:
            day_off = int(rng.integers(-320, -45))
        else:
            day_off = int(rng.integers(5, 82))
        svc = SERVICES[iid % len(SERVICES)][0]
        ctl = CONTROLS[iid % len(CONTROLS)][0]
        sev = 2
        desc = f"Known backlog maintenance item for {svc}"
        if cfg.risk_present and cfg.risk_start_day is not None and iid == 14:
            day_off = cfg.risk_start_day + 5
            svc = cfg.risk_service or "SVC-CARD-GW"
            ctl = "CTL-01" if svc == "SVC-CARD-GW" else "CTL-02"
            sev = 3
            desc = f"Open connection-pool sizing weakness identified under peak card retry load on {svc}"
        ev_dt = BASE_DATE + timedelta(days=day_off, hours=9)
        issue_rows.append(
            {
                "issue_id": f"ISS-{iid:04d}",
                "service_id": svc,
                "control_id": ctl,
                "severity": sev,
                "status": "open" if day_off > 0 else "monitoring",
                "event_ts": _fmt_ts(ev_dt),
                "observed_ts": _fmt_ts(ev_dt + timedelta(hours=1)),
                "description": desc,
            }
        )
    _write_csv(
        vdir / "issues.csv",
        ["issue_id", "service_id", "control_id", "severity", "status", "event_ts", "observed_ts", "description"],
        issue_rows,
    )

    # 10. Business Events (5-10 rows)
    biz_events = [
        ("BIZ-001", "SVC-WEB-CHK", "quarter_start_traffic", 4, "Standard start-of-month payment volume shift"),
        ("BIZ-002", "SVC-ACH-CLR", "month_end_settlement", 28, "Month-end batch clearing window"),
        ("BIZ-003", "SVC-MOB-API", "promotional_campaign", 41, "Three-day digital wallet cashback marketing promotion"),
        ("BIZ-004", "SVC-WEB-CHK", "promotional_campaign", 42, "Merchant partner flash promotion lifting web checkout volume"),
        ("BIZ-005", "SVC-ACH-CLR", "month_end_settlement", 58, "Second month-end clearing peak"),
        ("BIZ-006", "SVC-CARD-GW", "card_network_maintenance", 72, "Scheduled downstream card scheme settlement maintenance window"),
    ]
    biz_rows = []
    for bid, svc, etype, d, desc in biz_events:
        ev_dt = BASE_DATE + timedelta(days=d, hours=8)
        biz_rows.append(
            {
                "event_id": bid,
                "service_id": svc,
                "event_type": etype,
                "event_ts": _fmt_ts(ev_dt),
                "observed_ts": _fmt_ts(ev_dt + timedelta(minutes=30)),
                "description": desc,
            }
        )
    _write_csv(
        vdir / "business_events.csv",
        ["event_id", "service_id", "event_type", "event_ts", "observed_ts", "description"],
        biz_rows,
    )

    # 11. Separate Evaluation-Only File (MUST NOT be read by detection system as analytical input)
    eval_only_dir = out_root / "_eval_only"
    eval_only_dir.mkdir(parents=True, exist_ok=True)
    if cfg.risk_present and cfg.risk_start_day is not None:
        eval_payload = {
            "version": cfg.version,
            "risk_present": True,
            "intended_scenario": "Connection-pool & retry contention degrading card authorization reliability",
            "business_objective": "OBJ-AUTH",
            "risk_service": cfg.risk_service,
            "coupled_service": coupled_service,
            "risk_start_day": cfg.risk_start_day,
            "reasonable_detection_window": {
                "earliest_day": cfg.risk_start_day + 4,
                "latest_day": cfg.risk_start_day + 28,
            },
            "supporting_domains": [
                "service_telemetry",
                "authorization_aggregates",
                "incidents",
                "control_tests",
                "issues",
                "customer_impact",
            ] + ([] if "security_fraud_alerts" in cfg.drop_domains else ["security_fraud_alerts"]),
            "expected_non_alert_decoys": [
                {"id": "DECOY-INC-ACH", "day": 21, "service": "SVC-ACH-CLR", "reason": "Isolated resolved mount incident"},
                {"id": "DECOY-BIZ-PROMO", "days": [41, 42, 43], "services": ["SVC-MOB-API", "SVC-WEB-CHK"], "reason": "Volume spike explained by promotional campaign"},
                {"id": "DECOY-GAP-TREAS", "day": 52, "service": "SVC-TREAS-RPT", "reason": "12-hour telemetry collection gap"},
            ],
        }
    else:
        eval_payload = {
            "version": cfg.version,
            "risk_present": False,
            "intended_scenario": "Baseline, isolated noise, and decoys only (no emerging risk)",
            "business_objective": None,
            "risk_service": None,
            "reasonable_detection_window": None,
            "expected_outcome": "none",
            "expected_non_alert_decoys": [
                {"id": "DECOY-INC-ACH", "day": 21, "service": "SVC-ACH-CLR"},
                {"id": "DECOY-BIZ-PROMO", "days": [41, 42, 43], "services": ["SVC-MOB-API", "SVC-WEB-CHK"]},
                {"id": "DECOY-GAP-TREAS", "day": 52, "service": "SVC-TREAS-RPT"},
            ],
        }

    (eval_only_dir / f"{cfg.version}_eval.json").write_text(json.dumps(eval_payload, indent=2), encoding="utf-8")
    total_rows = (
        len(telemetry_rows)
        + len(auth_rows)
        + len(alert_rows)
        + len(impact_rows)
        + len(incident_rows)
        + len(change_rows)
        + len(ctl_rows)
        + len(issue_rows)
        + len(biz_rows)
    )
    return {
        "version": cfg.version,
        "total_event_rows": total_rows,
        "telemetry": len(telemetry_rows),
        "auth_aggregates": len(auth_rows),
        "security_alerts": len(alert_rows),
        "customer_impact": len(impact_rows),
        "incidents": len(incident_rows),
        "changes": len(change_rows),
        "control_tests": len(ctl_rows),
        "issues": len(issue_rows),
        "business_events": len(biz_rows),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate 5 synthetic UC04 payment risk dataset versions.")
    parser.add_argument("--out", type=Path, default=Path("data/datasets"), help="Output directory root.")
    parser.add_argument("--versions", nargs="*", default=list(VERSION_PRESETS.keys()), help="Versions to generate.")
    args = parser.parse_args(argv)

    summaries = []
    for name in args.versions:
        cfg = VERSION_PRESETS[name]
        summaries.append(generate_version(cfg, args.out))

    print("=== Synthetic Dataset Generation Complete ===")
    for s in summaries:
        print(
            f"  {s['version']:<8} | total={s['total_event_rows']:,} | tel={s['telemetry']:,} "
            f"| auth={s['auth_aggregates']:,} | sec={s['security_alerts']:,} | imp={s['customer_impact']:,} "
            f"| inc={s['incidents']} | chg={s['changes']} | ctl={s['control_tests']} | iss={s['issues']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
