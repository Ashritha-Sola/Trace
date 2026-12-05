#!/usr/bin/env python3
"""pyseed — High-throughput data seeder CLI for Risk Radar (UC04 Temporal Emergence).

Seeds CSV, JSON, JSONL, ZIP, directory, or challenges.txt files (up to 90K+ records)
into Risk Radar, runs the Knowledge Graph + Temporal Emergence pipeline, and optionally
pushes to a running FastAPI server.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

from backend.app.config import get_settings
from backend.app.ingestion import load_dataset_from_path
from backend.app.replay import ReplayEngine


def seed_data(
    source: Path,
    ground_truth_path: Path | None = None,
    server_url: str | None = None,
    dataset_name: str | None = None,
    clear_existing: bool = True,
    run_all: bool = True,
) -> dict:
    records, gt, entities = load_dataset_from_path(source)
    if ground_truth_path is not None:
        _, extra_gt, extra_ents = load_dataset_from_path(ground_truth_path)
        if extra_gt:
            gt = extra_gt
        if extra_ents:
            entities.extend(extra_ents)

    ds_name = dataset_name or source.stem or "Seeded Dataset"

    if server_url:
        base = server_url.rstrip("/")
        payload = {
            "dataset_name": ds_name,
            "records": [r.model_dump() for r in records],
            "entities": [e.model_dump() for e in entities],
            "ground_truth": [g.model_dump() for g in gt],
            "clear_existing": clear_existing,
        }
        with httpx.Client(timeout=180.0) as client:
            resp = client.post(f"{base}/api/seed", json=payload)
            resp.raise_for_status()
            result = resp.json()
            if run_all and result.get("max_day", 0) > 0:
                run_resp = client.post(f"{base}/api/replay/run-all")
                run_resp.raise_for_status()
                state = run_resp.json()
                insights = state.get("insights", [])
                result["current_day"] = state.get("current_day", result.get("max_day", 0))
                result["insights"] = insights
                result["graph_nodes"] = len(state.get("abstract_map", {}).get("nodes", []))
                result["graph_edges"] = len(state.get("abstract_map", {}).get("edges", []))
                result["emerging_count"] = sum(1 for i in insights if i["status"] == "emerging")
                result["ambiguous_count"] = sum(1 for i in insights if i["status"] == "ambiguous")
                result["unknown_count"] = sum(1 for i in insights if i["status"] == "unknown_pattern")
                result["suppressed_count"] = sum(1 for i in insights if i["status"] == "none")
            return result

    settings = get_settings()
    engine = ReplayEngine(settings=settings, auto_load_store=not clear_existing)
    summary = engine.load_dataset(
        records,
        gt,
        entities=entities,
        dataset_name=ds_name,
        clear_existing=clear_existing,
        persist=True,
        log_seed=True,
    )
    if run_all and engine.max_day > 0:
        engine.run_all(log_audit=True)
    final_day = engine.current_day
    insights = engine.daily_insights.get(final_day, []) if final_day > 0 else []
    return {
        **summary,
        "current_day": final_day,
        "graph_nodes": engine.kg.graph.number_of_nodes(),
        "graph_edges": engine.kg.graph.number_of_edges(),
        "emerging_count": sum(1 for i in insights if i.status == "emerging"),
        "ambiguous_count": sum(1 for i in insights if i.status == "ambiguous"),
        "unknown_count": sum(1 for i in insights if i.status == "unknown_pattern"),
        "suppressed_count": sum(1 for i in insights if i.status == "none"),
        "insights": [i.model_dump() for i in insights],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pyseed",
        description="Seed real or synthetic risk artifact datasets (up to 90K+ records) into Risk Radar.",
    )
    parser.add_argument(
        "source",
        type=Path,
        help="Path to CSV, JSON, JSONL, ZIP, directory, or challenges.txt dataset.",
    )
    parser.add_argument("--ground-truth", type=Path, default=None, help="Optional separate ground-truth CSV/JSON file.")
    parser.add_argument("--name", type=str, default=None, help="Optional dataset display name (e.g. 'Card Payments').")
    parser.add_argument("--server", type=str, default=None, help="Optional running Risk Radar API URL.")
    parser.add_argument("--append", action="store_true", help="Append to existing seeded records instead of clearing first.")
    parser.add_argument("--no-run", action="store_true", help="Seed records at Day 0 without advancing the replay clock.")
    parser.add_argument("--json", action="store_true", help="Print full JSON summary output.")
    args = parser.parse_args(argv)

    if not args.source.exists():
        print(f"[pyseed] Error: source path not found: {args.source}", file=sys.stderr)
        return 1

    result = seed_data(
        source=args.source,
        ground_truth_path=args.ground_truth,
        server_url=args.server,
        dataset_name=args.name,
        clear_existing=not args.append,
        run_all=not args.no_run,
    )

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    print("=== pyseed Summary ===")
    print(f"Dataset            : {result.get('dataset_name', '-')}")
    print(f"Records seeded     : {result.get('records_loaded', 0)}")
    print(f"Catalogue entities : {result.get('entities_loaded', 0)}")
    print(f"Ground truth rows  : {result.get('ground_truth_loaded', 0)}")
    print(f"Simulated timeline : Day 0 -> Day {result.get('max_day', 0)} (at Day {result.get('current_day', 0)})")
    if "graph_nodes" in result:
        print(f"Knowledge Graph    : {result['graph_nodes']} nodes, {result['graph_edges']} edges")
        print(
            f"Final Day Insights : {result.get('emerging_count', 0)} emerging | "
            f"{result.get('ambiguous_count', 0)} ambiguous | "
            f"{result.get('unknown_count', 0)} unknown | "
            f"{result.get('suppressed_count', 0)} suppressed"
        )
    for ins in result.get("insights", []):
        print(
            f"  - [{ins['status'].upper()}] {ins['id']} | {ins['risk']} "
            f"(conf={ins['confidence']:.2f}, evidence={ins.get('evidence_count', len(ins['evidence']))} records)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
