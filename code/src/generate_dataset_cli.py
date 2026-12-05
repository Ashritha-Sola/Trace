#!/usr/bin/env python3
"""Standalone CLI to generate a fresh synthetic Trace dataset on every run.

Each execution picks a new random seed and scenario parameters (unless overridden via flags),
generates:
  1. A full multi-CSV challenge folder under `<out>/<name>/` (+ `_eval_only/<name>_eval.json`)
  2. A ready-to-upload `<out>/<name>.zip` archive (for the UI "Upload CSV" button)
  3. A single flat `<out>/<name>_flat.csv` records file (for single-CSV upload testing)

And runs all 13 quality checks from `review_data.py`.
"""

from __future__ import annotations

import argparse
import csv
import random
import secrets
import sys
import zipfile
from datetime import datetime
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
REPO_ROOT = SRC_DIR.parents[1]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from backend.app.challenge_adapter import load_challenge_folder  # noqa: E402
from generate_datasets import GeneratorConfig, generate_version  # noqa: E402
from review_data import review_version  # noqa: E402


FLAT_COLUMNS = [
    "id",
    "type",
    "ts",
    "day",
    "text",
    "severity",
    "app",
    "control",
    "process",
    "bu",
    "objective",
    "failure_mode",
    "risk_theme",
    "status",
    "contradicts",
    "completeness",
    "delayed",
]


def _pick_config(args: argparse.Namespace) -> GeneratorConfig:
    seed = args.seed if args.seed is not None else secrets.SystemRandom().randrange(100_000, 999_999)
    # Scenario parameters derive from the seed, so the same seed reproduces the same dataset end to end.
    rng = random.Random(seed)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = args.name or f"trace_ds_{stamp}_{seed}"

    if args.no_risk:
        risk_present = False
    elif args.risk:
        risk_present = True
    else:
        risk_present = rng.random() < 0.8

    service = args.service or rng.choice(["SVC-CARD-GW", "SVC-PROC-ADP"])
    start_day = args.start_day if args.start_day is not None else rng.randint(35, 52)
    strength = args.strength if args.strength is not None else round(rng.uniform(0.72, 1.15), 2)
    decoys = args.decoys if args.decoys is not None else rng.randint(3, 6)
    drop_domains = ["security_fraud_alerts"] if (args.drop_alerts or (not args.keep_alerts and rng.random() < 0.25)) else []

    return GeneratorConfig(
        version=name,
        seed=seed,
        risk_present=risk_present,
        risk_start_day=start_day if risk_present else None,
        risk_service=service if risk_present else None,
        signal_strength=strength if risk_present else 0.0,
        drop_domains=drop_domains,
        decoy_count=decoys,
    )


def _export_zip(vdir: Path, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for csv_file in sorted(vdir.glob("*.csv")):
            zf.write(csv_file, arcname=csv_file.name)


def _export_flat_csv(records: list, flat_path: Path) -> int:
    with flat_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FLAT_COLUMNS)
        writer.writeheader()
        for r in records:
            writer.writerow({col: getattr(r, col) for col in FLAT_COLUMNS})
    return len(records)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a unique synthetic Trace dataset on every run."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "generated_datasets",
        help="Output directory (default: ./generated_datasets). Use --into-app to write directly under code/src/data/generated.",
    )
    parser.add_argument(
        "--into-app",
        action="store_true",
        help="Write the challenge folder under code/src/data/generated so Trace discovers it automatically.",
    )
    parser.add_argument("--name", type=str, default=None, help="Dataset folder/file name (default: timestamp + seed).")
    parser.add_argument("--seed", type=int, default=None, help="Random seed (default: fresh random seed each run).")
    parser.add_argument("--risk", action="store_true", help="Force an emerging-risk scenario.")
    parser.add_argument("--no-risk", action="store_true", help="Force a null/baseline-only scenario.")
    parser.add_argument("--service", choices=["SVC-CARD-GW", "SVC-PROC-ADP"], default=None, help="Target risk service.")
    parser.add_argument("--start-day", type=int, default=None, help="Day the emerging risk starts (e.g. 35..52).")
    parser.add_argument("--strength", type=float, default=None, help="Signal strength multiplier (e.g. 0.68..1.2).")
    parser.add_argument("--decoys", type=int, default=None, help="Number of decoy/noise bursts.")
    parser.add_argument("--drop-alerts", action="store_true", help="Omit security_fraud_alerts.csv (harder variant).")
    parser.add_argument("--keep-alerts", action="store_true", help="Always include security_fraud_alerts.csv.")
    parser.add_argument("--no-zip", action="store_true", help="Skip creating the uploadable .zip archive.")
    parser.add_argument("--no-flat", action="store_true", help="Skip creating the single uploadable flat .csv.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    info = run(args)

    print("=== Trace Synthetic Dataset Generated ===")
    print(f"  Name        : {info['name']}")
    print(f"  Seed        : {info['seed']}")
    print(f"  Risk?       : {info['risk_present']} (service={info['risk_service']}, start_day={info['risk_start_day']}, strength={info['signal_strength']})")
    print(f"  Drop domains: {info['drop_domains'] or 'none'} | Decoys: {info['decoy_count']}")
    print(f"  Raw rows    : {info['raw_rows']:,} -> {info['signal_records']:,} signal records over {info['days']} days")
    print(f"  13-check QA : {'PASS' if info['qa_pass'] else 'FAIL'} (issues={len(info['qa_issues'])})")
    for iss in info["qa_issues"]:
        print(f"    - {iss}")
    print(f"  Folder      : {info['folder']}")
    if info["zip"]:
        print(f"  Upload ZIP  : {info['zip']}")
    if info["flat_csv"]:
        print(f"  Upload CSV  : {info['flat_csv']} ({info['flat_rows']:,} extracted signal rows)")
    return 0 if info["qa_pass"] else 1


def run(args: argparse.Namespace, app_data_dir: Path | None = None) -> dict:
    """Generate one dataset and return a structured summary (used by the CLI and by POST /api/datasets/generate)."""
    cfg = _pick_config(args)
    out_root = (Path(app_data_dir or SRC_DIR / "data") / "generated") if args.into_app else args.out.resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    summary = generate_version(cfg, out_root)
    vdir = out_root / cfg.version
    review = review_version(out_root, cfg.version)

    # In-app mode keeps the exports beside the dataset but under "_exports" (underscore folders are never
    # discovered as datasets), so Data Explorer lists each generated dataset once and offers the files as downloads.
    export_dir = (out_root / "_exports") if args.into_app else out_root
    zip_path = export_dir / f"{cfg.version}.zip"
    flat_path = export_dir / f"{cfg.version}_flat.csv"
    if not args.no_zip:
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        _export_zip(vdir, zip_path)
    records, _, _ = load_challenge_folder(vdir)  # what the engine will actually replay
    flat_rows = 0
    if not args.no_flat:
        flat_path.parent.mkdir(parents=True, exist_ok=True)
        flat_rows = _export_flat_csv(records, flat_path)

    return {
        "name": cfg.version,
        "seed": cfg.seed,
        "risk_present": cfg.risk_present,
        "risk_service": cfg.risk_service,
        "risk_start_day": cfg.risk_start_day,
        "signal_strength": cfg.signal_strength,
        "drop_domains": list(cfg.drop_domains),
        "decoy_count": cfg.decoy_count,
        "raw_rows": int(summary.get("total_event_rows", 0)),
        "days": max((r.day for r in records), default=0),
        "signal_records": len(records),
        "qa_pass": bool(review["pass"]),
        "qa_issues": list(review["issues"]),
        "folder": str(vdir),
        "zip": None if args.no_zip else str(zip_path),
        "flat_csv": None if args.no_flat else str(flat_path),
        "flat_rows": flat_rows,
    }

if __name__ == "__main__":
    raise SystemExit(main())
