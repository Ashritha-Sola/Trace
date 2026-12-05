#!/usr/bin/env python3
"""One-command evaluation harness, threshold tuner, and A-E version benchmark for Risk Radar (UC04)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from backend.app.challenge_adapter import load_challenge_folder
from backend.app.config import get_settings, load_threshold_config
from backend.app.eval_harness import evaluate_engine, tune_thresholds
from backend.app.ingestion import load_records_from_path, load_seeded_store
from backend.app.replay import ReplayEngine


def evaluate_versions_suite(root: Path) -> dict[str, Any]:
    """Run frozen thresholds across versions main, reseed, shifted, null, and hard."""
    cfg = load_threshold_config()
    eval_dir = root / "_eval_only"
    versions = ["main", "reseed", "shifted", "null", "hard"]
    results: list[dict[str, Any]] = []

    for ver in versions:
        vdir = root / ver
        eval_file = eval_dir / f"{ver}_eval.json"
        if not vdir.exists() or not eval_file.exists():
            continue
        gt = json.loads(eval_file.read_text(encoding="utf-8"))
        records, entities, meta = load_challenge_folder(vdir)

        eng = ReplayEngine(threshold_cfg=cfg, auto_load_store=False)
        eng.load_dataset(records, entities=entities, dataset_name=ver, clear_existing=True, persist=False, log_seed=False)
        daily = eng.run_all(log_audit=False)

        risk_present = bool(gt.get("risk_present", False))
        target_svc = gt.get("risk_service")
        coupled_svc = gt.get("coupled_service")
        win = gt.get("reasonable_detection_window") or {}
        earliest = win.get("earliest_day")
        latest = win.get("latest_day")

        target_emerging_days: list[int] = []
        false_emerging_days: list[int] = []
        ambiguous_target_days: list[int] = []

        for d in range(1, eng.max_day + 1):
            for ins in daily.get(d, []):
                if ins.status == "emerging":
                    if risk_present and (target_svc in ins.entities or coupled_svc in ins.entities):
                        target_emerging_days.append(d)
                    else:
                        false_emerging_days.append(d)
                elif ins.status in {"ambiguous", "unknown_pattern"}:
                    if risk_present and (target_svc in ins.entities or coupled_svc in ins.entities):
                        ambiguous_target_days.append(d)

        final_insights = [i for i in daily.get(eng.max_day, []) if i.status != "none"]
        final_state = final_insights[0].status if final_insights else "none"

        if not risk_present:
            passed = len(false_emerging_days) == 0 and len(target_emerging_days) == 0
            detected_day = None
            timing_err = 0
            false_alerts = len(false_emerging_days)
            note = "Clean null baseline (0 false emerging alerts)" if passed else f"False emerging alerts on days {false_emerging_days}"
        else:
            detected_day = target_emerging_days[0] if target_emerging_days else (ambiguous_target_days[0] if ambiguous_target_days else None)
            if target_emerging_days:
                first_em = target_emerging_days[0]
                if earliest <= first_em <= latest:
                    timing_err = 0
                    passed = len(false_emerging_days) == 0
                    note = f"Detected emerging on Day {first_em} within [{earliest}, {latest}]"
                elif first_em < earliest:
                    timing_err = first_em - earliest
                    passed = False
                    note = f"Too early: Day {first_em} < {earliest}"
                else:
                    timing_err = first_em - latest
                    passed = False
                    note = f"Too late: Day {first_em} > {latest}"
            else:
                timing_err = None
                passed = False
                note = f"Never reached emerging (ambiguous days: {ambiguous_target_days[:5]})"
            false_alerts = len(false_emerging_days)

        results.append(
            {
                "version": ver,
                "risk_present": risk_present,
                "target_service": target_svc,
                "acceptable_window": [earliest, latest] if risk_present else None,
                "detected_day": detected_day,
                "timing_error_days": timing_err,
                "false_alerts": false_alerts,
                "final_state": final_state,
                "signals_extracted": meta["extracted_signal_records"],
                "pass": passed,
                "note": note,
            }
        )
    return {"versions": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="evaluate",
        description="Evaluate Risk Radar detection accuracy, day-window compliance, and false alarms.",
    )
    parser.add_argument("--data", type=Path, default=None, help="Path to dataset file/dir/zip (defaults to seeded store).")
    parser.add_argument("--ground-truth", type=Path, default=None, help="Path to ground-truth CSV/JSON.")
    parser.add_argument("--versions", type=Path, default=None, help="Run frozen-threshold benchmark across A-E dataset versions root (e.g. data/datasets).")
    parser.add_argument("--tune", action="store_true", help="Run grid-search threshold tuning against ground truth.")
    parser.add_argument("--json", action="store_true", help="Output raw JSON report.")
    args = parser.parse_args(argv)

    if args.versions is not None:
        suite = evaluate_versions_suite(args.versions)
        if args.json:
            print(json.dumps(suite, indent=2))
            return 0 if all(r["pass"] for r in suite["versions"]) else 1
        print("=== Cross-Version Evaluation (Frozen Thresholds from Version A) ===")
        print(f"{'Version':<9} {'Risk?':<6} {'Window':<10} {'Detected':<9} {'Err(d)':<7} {'False':<6} {'Final':<10} {'Result':<6} {'Note'}")
        print("-" * 100)
        for r in suite["versions"]:
            win = f"[{r['acceptable_window'][0]},{r['acceptable_window'][1]}]" if r["acceptable_window"] else "-"
            det = str(r["detected_day"]) if r["detected_day"] is not None else "-"
            err = str(r["timing_error_days"]) if r["timing_error_days"] is not None else "-"
            tag = "PASS" if r["pass"] else "FAIL"
            print(
                f"{r['version']:<9} {str(r['risk_present']):<6} {win:<10} {det:<9} {err:<7} "
                f"{r['false_alerts']:<6} {r['final_state']:<10} {tag:<6} {r['note']}"
            )
        return 0 if all(r["pass"] for r in suite["versions"]) else 1

    settings = get_settings()
    if args.data is not None:
        records, gt = load_records_from_path(args.data)
    else:
        records, gt, _, _ = load_seeded_store(settings.seeded_records_path, settings.ground_truth_path)

    if args.ground_truth is not None:
        _, extra_gt = load_records_from_path(args.ground_truth)
        if extra_gt:
            gt = extra_gt

    if not records or not gt:
        print(
            "[evaluate] Error: Both records and ground truth must be provided or seeded via pyseed.py first.",
            file=sys.stderr,
        )
        return 1

    if args.tune:
        tuned = tune_thresholds(records, gt)
        report = tuned["best_report"]
        print(f"Best Tuned Params: {tuned['best_params']}")
    else:
        report = evaluate_engine(records, gt, settings=settings)

    if args.json:
        print(json.dumps(report, indent=2))
        return 0 if report["failed"] == 0 else 1

    print("=== Risk Radar Evaluation Report ===")
    print(
        f"Scenarios: {report['passed']}/{report['total_scenarios']} PASSED "
        f"(pass_rate={report['pass_rate']:.1%}, false_alerts={report['false_alerts']})"
    )
    print("-" * 88)
    print(f"{'Scenario':<16} {'Expected':<10} {'Window':<10} {'Detected':<10} {'Status':<8} {'Reason'}")
    print("-" * 88)
    for row in report["results"]:
        win = f"[{row['acceptable_window'][0]},{row['acceptable_window'][1]}]"
        det = str(row["detected_day"]) if row["detected_day"] is not None else "-"
        tag = "PASS" if row["pass"] else "FAIL"
        print(f"{row['scenario_id']:<16} {row['expected_status']:<10} {win:<10} {det:<10} {tag:<8} {row['reason']}")
    print("-" * 88)
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
