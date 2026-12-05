#!/usr/bin/env python3
"""One-command evaluation harness, threshold tuner, and A-E version benchmark for Risk Radar (UC04)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from backend.app.config import get_settings, load_threshold_config
from backend.app.eval_harness import evaluate_challenge_version, evaluate_engine, tune_thresholds
from backend.app.ingestion import load_records_from_path, load_seeded_store


def evaluate_versions_suite(root: Path) -> dict[str, Any]:
    """Run frozen thresholds across versions main, reseed, shifted, null, and hard."""
    cfg = load_threshold_config()
    eval_dir = root / "_eval_only"
    results: list[dict[str, Any]] = []
    for ver in ["main", "reseed", "shifted", "null", "hard"]:
        vdir = root / ver
        eval_file = eval_dir / f"{ver}_eval.json"
        if not vdir.exists() or not eval_file.exists():
            continue
        gt = json.loads(eval_file.read_text(encoding="utf-8"))
        results.append(evaluate_challenge_version(vdir, gt, cfg))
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
        print(f"{'Version':<9} {'Risk?':<6} {'Window':<10} {'Detected':<9} {'Err(d)':<7} {'False':<6} {'OffAmb':<7} {'Final':<10} {'Result':<6} {'Note'}")
        print("-" * 100)
        for r in suite["versions"]:
            win = f"[{r['acceptable_window'][0]},{r['acceptable_window'][1]}]" if r["acceptable_window"] else "-"
            det = str(r["detected_day"]) if r["detected_day"] is not None else "-"
            err = str(r["timing_error_days"]) if r["timing_error_days"] is not None else "-"
            tag = "PASS" if r["pass"] else "FAIL"
            print(
                f"{r['version']:<9} {str(r['risk_present']):<6} {win:<10} {det:<9} {err:<7} "
                f"{r['false_alerts']:<6} {r['off_target_ambiguous']:<7} {r['final_state']:<10} {tag:<6} {r['note']}"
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
