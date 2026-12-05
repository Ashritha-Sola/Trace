"""Evaluation harness & threshold tuner against ground-truth scenario expectations."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from .config import AppSettings, ThresholdConfig, get_settings, load_threshold_config
from .replay import ReplayEngine
from .schemas import GroundTruthEntry, Insight, Record


def _match_insight_to_gt(insight: Insight, gt: GroundTruthEntry) -> bool:
    """Label-free match: evidence overlap or affected entities only. Scenario labels never reach insights (ISS-09)."""
    if gt.required_evidence:
        overlap = set(insight.evidence) & set(gt.required_evidence)
        if len(overlap) >= max(1, len(gt.required_evidence) // 2):
            return True
    if gt.affected_entities and set(insight.entities) & set(gt.affected_entities):
        return True
    return False


def evaluate_engine(
    records: list[Record],
    ground_truth: list[GroundTruthEntry],
    threshold_cfg: ThresholdConfig | None = None,
    settings: AppSettings | None = None,
) -> dict[str, Any]:
    """Run full day-by-day replay and evaluate against ground-truth detection windows."""
    cfg = threshold_cfg or load_threshold_config()
    engine = ReplayEngine(settings=settings, threshold_cfg=cfg, auto_load_store=False)
    engine.load_dataset(records, ground_truth, clear_existing=True, persist=False, log_seed=False)
    daily_insights = engine.run_all(log_audit=False)

    max_day = engine.max_day
    scenario_results: list[dict[str, Any]] = []
    passed_count = 0
    false_alerts = 0

    for gt in ground_truth:
        first_matching_day: int | None = None
        first_matching_insight: Insight | None = None
        all_emerging_days: list[int] = []
        all_ambiguous_days: list[int] = []

        for d in range(1, max_day + 1):
            for ins in daily_insights.get(d, []):
                if not _match_insight_to_gt(ins, gt):
                    continue
                if ins.status == "emerging":
                    all_emerging_days.append(d)
                elif ins.status in {"ambiguous", "unknown_pattern"}:
                    all_ambiguous_days.append(d)

                if first_matching_day is None and (
                    ins.status == gt.expected_status
                    or (gt.expected_status == "ambiguous" and ins.status == "unknown_pattern")
                ):
                    first_matching_day = d
                    first_matching_insight = ins

        if gt.expected_status == "none":
            # Must NOT trigger an emerging insight
            passed = len(all_emerging_days) == 0
            if not passed:
                false_alerts += len(all_emerging_days)
            reason = (
                "Correctly suppressed noise (0 false emerging alerts)."
                if passed
                else f"False emerging alert raised on day(s) {all_emerging_days}."
            )
        elif gt.expected_status in {"ambiguous", "unknown_pattern"}:
            passed = (
                first_matching_day is not None
                and gt.earliest_day <= first_matching_day <= gt.latest_day
                and len(all_emerging_days) == 0
            )
            if all_emerging_days:
                false_alerts += 1
                reason = f"Raised premature definitive emerging alert on day(s) {all_emerging_days} instead of {gt.expected_status}."
            elif first_matching_day is None:
                reason = f"Did not flag {gt.expected_status} for human review."
            elif not (gt.earliest_day <= first_matching_day <= gt.latest_day):
                reason = f"Flagged {gt.expected_status} on day {first_matching_day}, outside window [{gt.earliest_day}, {gt.latest_day}]."
            else:
                reason = f"Flagged {gt.expected_status} in window on day {first_matching_day} with {len(first_matching_insight.open_questions if first_matching_insight else [])} open question(s)."
        else:
            # Expected: emerging within [earliest_day, latest_day]
            # Also fail if raised *before* earliest_day (too early counts as a miss per brief)
            too_early = [d for d in all_emerging_days if d < gt.earliest_day]
            in_window = [d for d in all_emerging_days if gt.earliest_day <= d <= gt.latest_day]
            if too_early:
                passed = False
                reason = f"Detected too early on day {too_early[0]} (earliest acceptable: {gt.earliest_day})."
            elif in_window:
                first_matching_day = in_window[0]
                passed = True
                reason = f"Detected emerging risk on day {first_matching_day} within window [{gt.earliest_day}, {gt.latest_day}]."
            else:
                passed = False
                late = [d for d in all_emerging_days if d > gt.latest_day]
                reason = (
                    f"Detected too late on day {late[0]} (latest acceptable: {gt.latest_day})."
                    if late
                    else f"Missed: never reached emerging status by day {max_day}."
                )

        if passed:
            passed_count += 1

        ev_coverage = 0.0
        if first_matching_insight and gt.required_evidence:
            ev_coverage = len(set(first_matching_insight.evidence) & set(gt.required_evidence)) / len(gt.required_evidence)

        scenario_results.append(
            {
                "scenario_id": gt.scenario_id,
                "expected_risk": gt.expected_risk,
                "expected_status": gt.expected_status,
                "acceptable_window": [gt.earliest_day, gt.latest_day],
                "detected_day": first_matching_day,
                "detected_risk": first_matching_insight.risk if first_matching_insight else None,
                "confidence": first_matching_insight.confidence if first_matching_insight else None,
                "evidence_coverage": round(ev_coverage, 3),
                "pass": passed,
                "reason": reason,
            }
        )

    # Every emerging insight that matches no ground-truth scenario is a false alert (ISS-09)
    for d, ins_list in daily_insights.items():
        for ins in ins_list:
            if ins.status == "emerging" and not any(_match_insight_to_gt(ins, gt) for gt in ground_truth):
                false_alerts += 1

    total = len(ground_truth)
    return {
        "total_scenarios": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "pass_rate": round(passed_count / total, 3) if total else 0.0,
        "false_alerts": false_alerts,
        "thresholds": cfg.thresholds,
        "rolling_window_days": cfg.rolling_window_days,
        "results": scenario_results,
    }


def tune_thresholds(
    records: list[Record],
    ground_truth: list[GroundTruthEntry],
    base_cfg: ThresholdConfig | None = None,
) -> dict[str, Any]:
    """Grid-search emerging & ambiguous thresholds and rolling window against ground truth."""
    cfg = deepcopy(base_cfg or load_threshold_config())
    best_score = (-1.0, 999)
    best_report: dict[str, Any] | None = None
    best_params: dict[str, Any] = {}

    for window in (5, 7, 10):
        for em_t in (0.55, 0.60, 0.65, 0.70, 0.75):
            for amb_t in (0.30, 0.38, 0.45):
                if amb_t >= em_t:
                    continue
                trial = deepcopy(cfg)
                trial.rolling_window_days = window
                trial.thresholds["emerging_threshold"] = em_t
                trial.thresholds["ambiguous_threshold"] = amb_t
                report = evaluate_engine(records, ground_truth, threshold_cfg=trial)
                score = (report["pass_rate"], -report["false_alerts"])
                if score > best_score:
                    best_score = score
                    best_report = report
                    best_params = {
                        "rolling_window_days": window,
                        "emerging_threshold": em_t,
                        "ambiguous_threshold": amb_t,
                    }

    return {
        "best_params": best_params,
        "best_report": best_report,
    }


_STATUS_RANK = {"emerging": 3, "ambiguous": 2, "unknown_pattern": 1, "none": 0}


def evaluate_challenge_version(vdir: Path, gt: dict[str, Any], cfg: ThresholdConfig | None = None) -> dict[str, Any]:
    """Score one challenge-folder version against its `_eval_only` labels.

    Labels are read by the caller from `_eval_only/<ver>_eval.json` and used only here, after a label-free replay.
    Shared by `evaluate.py --versions` and `/api/eval` so both report identical numbers.
    """
    from .challenge_adapter import load_challenge_folder

    cfg = cfg or load_threshold_config()
    records, entities, meta = load_challenge_folder(vdir)
    eng = ReplayEngine(threshold_cfg=cfg, auto_load_store=False)
    eng.load_dataset(
        records,
        entities=entities,
        dataset_name=vdir.name,
        clear_existing=True,
        persist=False,
        log_seed=False,
        restore_reviews=False,
    )
    daily = eng.run_all(log_audit=False)

    risk_present = bool(gt.get("risk_present", False))
    target_svc = gt.get("risk_service")
    coupled_svc = gt.get("coupled_service")
    targets = {s for s in (target_svc, coupled_svc) if s}
    win = gt.get("reasonable_detection_window") or {}
    earliest, latest = win.get("earliest_day"), win.get("latest_day")

    target_emerging: list[tuple[int, Insight]] = []
    false_emerging_days: list[int] = []
    ambiguous_target_days: list[int] = []
    off_target_ambiguous = 0
    for d in range(1, eng.max_day + 1):
        for ins in daily.get(d, []):
            on_target = risk_present and bool(targets & set(ins.entities))
            if ins.status == "emerging":
                (target_emerging.append((d, ins)) if on_target else false_emerging_days.append(d))
            elif ins.status in {"ambiguous", "unknown_pattern"}:
                if on_target:
                    ambiguous_target_days.append(d)
                else:
                    off_target_ambiguous += 1

    final = daily.get(eng.max_day, [])
    scoped = [i for i in final if targets & set(i.entities)] if risk_present else final
    final_state = max((i.status for i in scoped), key=lambda s: _STATUS_RANK.get(s, 0), default="none")

    first_ins = target_emerging[0][1] if target_emerging else None
    if not risk_present:
        passed = not false_emerging_days
        detected_day, timing_err = None, 0
        note = "Clean null baseline (0 false emerging alerts)" if passed else f"False emerging alerts on days {false_emerging_days[:10]}"
    elif target_emerging:
        first_em = target_emerging[0][0]
        detected_day = first_em
        if earliest <= first_em <= latest:
            timing_err, passed = 0, not false_emerging_days
            note = f"Detected emerging on Day {first_em} within [{earliest}, {latest}]"
        elif first_em < earliest:
            timing_err, passed, note = first_em - earliest, False, f"Too early: Day {first_em} < {earliest}"
        else:
            timing_err, passed, note = first_em - latest, False, f"Too late: Day {first_em} > {latest}"
    else:
        detected_day = ambiguous_target_days[0] if ambiguous_target_days else None
        timing_err, passed = None, False
        note = f"Never reached emerging (ambiguous days: {ambiguous_target_days[:5]})"

    return {
        "version": vdir.name,
        "risk_present": risk_present,
        "target_service": target_svc,
        "acceptable_window": [earliest, latest] if risk_present else None,
        "detected_day": detected_day,
        "timing_error_days": timing_err,
        "false_alerts": len(false_emerging_days),
        "off_target_ambiguous": off_target_ambiguous,
        "final_state": final_state,
        "signals_extracted": meta["extracted_signal_records"],
        "pass": passed,
        "note": note,
        "scenario_row": {
            "scenario_id": gt.get("version", vdir.name),
            "expected_risk": gt.get("intended_scenario"),
            "expected_status": "emerging" if risk_present else "none",
            "acceptable_window": [earliest, latest] if risk_present else [1, eng.max_day],
            "detected_day": detected_day,
            "detected_risk": first_ins.risk if first_ins else None,
            "confidence": first_ins.confidence if first_ins else None,
            "pass": passed,
            "reason": note,
        },
        "max_day": eng.max_day,
    }


# ---------------------------------------------------------------------------------------------------------------
# Baselines and ablations (same protocol as evaluate_challenge_version: first on-target alert must fall inside the
# labelled window; every alert-day that does not touch the labelled risk services is a false alert).
# Baselines see exactly the records the engine sees, released on their observed day; labels are used only to score.
# ---------------------------------------------------------------------------------------------------------------

def _score_alert_days(alerts: list[tuple[int, set[str]]], gt: dict[str, Any]) -> dict[str, Any]:
    risk_present = bool(gt.get("risk_present", False))
    targets = {s for s in (gt.get("risk_service"), gt.get("coupled_service")) if s}
    win = gt.get("reasonable_detection_window") or {}
    lo, hi = win.get("earliest_day"), win.get("latest_day")
    on = sorted({d for d, ents in alerts if risk_present and targets & ents})
    false_days = sorted({d for d, ents in alerts if not (risk_present and targets & ents)})
    detected = on[0] if on else None
    if not risk_present:
        passed = not false_days
    else:
        passed = detected is not None and lo <= detected <= hi and not false_days
    return {"detected_day": detected, "false_alert_days": len(false_days), "pass": passed,
            "acceptable_window": [lo, hi] if risk_present else None}


def _baseline_severity(records: list[Record], min_sev: int = 4) -> list[tuple[int, set[str]]]:
    """Single-signal rule: alert on any individual record at or above a severity level."""
    return [(r.day, {r.app} if r.app else set()) for r in records if r.severity >= min_sev]


def _baseline_daily_count(records: list[Record], min_count: int = 3) -> list[tuple[int, set[str]]]:
    """Volume rule: alert when one service receives at least `min_count` signals on a single day."""
    counts: dict[tuple[int, str], int] = {}
    for r in records:
        if r.app:
            counts[(r.day, r.app)] = counts.get((r.day, r.app), 0) + 1
    return [(d, {svc}) for (d, svc), n in counts.items() if n >= min_count]


def ablation_configs(cfg: ThresholdConfig) -> list[tuple[str, str, ThresholdConfig]]:
    """Full model plus one-component-removed variants. Each is the frozen config with exactly one change."""
    out: list[tuple[str, str, ThresholdConfig]] = [("full", "Full model (frozen thresholds)", cfg)]

    no_window = cfg.model_copy(deep=True)
    no_window.rolling_window_days = 1
    out.append(("no_accumulation", "Ablation: no temporal accumulation (1-day window)", no_window))

    no_gates = cfg.model_copy(deep=True)
    no_gates.thresholds = {**cfg.thresholds, "min_persistence_days": 1, "min_source_diversity": 1}
    out.append(("no_gates", "Ablation: no persistence / source-diversity gates", no_gates))

    no_contra = cfg.model_copy(deep=True)
    no_contra.penalties = {**cfg.penalties, "contradiction_weight": 0.0}
    out.append(("no_contradiction", "Ablation: no contradiction penalty", no_contra))

    no_graph = cfg.model_copy(deep=True)
    no_graph.weights = {**cfg.weights, "graph_connectedness": 0.0}
    out.append(("no_graph_score", "Ablation: graph connectedness removed from the score", no_graph))
    return out


def compare_methods(versions: list[tuple[str, Path, dict[str, Any]]], cfg: ThresholdConfig | None = None) -> dict[str, Any]:
    """Score baselines, the full model and its ablations on every labelled version with one protocol."""
    from .challenge_adapter import load_challenge_folder

    cfg = cfg or load_threshold_config()
    methods: list[dict[str, Any]] = [
        {"id": "baseline_severity", "label": "Baseline: single-signal severity ≥ 4", "kind": "baseline", "results": []},
        {"id": "baseline_count", "label": "Baseline: ≥ 3 signals on one service in a day", "kind": "baseline", "results": []},
    ]
    abl = ablation_configs(cfg)
    methods += [{"id": mid, "label": label, "kind": "model" if mid == "full" else "ablation", "results": []} for mid, label, _ in abl]
    by_id = {m["id"]: m for m in methods}

    for name, vdir, gt in versions:
        records, _, _ = load_challenge_folder(vdir)
        by_id["baseline_severity"]["results"].append({"version": name, **_score_alert_days(_baseline_severity(records), gt)})
        by_id["baseline_count"]["results"].append({"version": name, **_score_alert_days(_baseline_daily_count(records), gt)})
        for mid, _, c in abl:
            res = evaluate_challenge_version(vdir, gt, c)
            by_id[mid]["results"].append({"version": name, "detected_day": res["detected_day"] if res["risk_present"] and res["timing_error_days"] is not None else None,
                                          "false_alert_days": res["false_alerts"], "off_target_ambiguous": res["off_target_ambiguous"],
                                          "pass": res["pass"], "acceptable_window": res["acceptable_window"]})
    for m in methods:
        rs = m["results"]
        m["passed"] = sum(1 for r in rs if r["pass"])
        m["false_alert_days"] = sum(r["false_alert_days"] for r in rs)
        m["total"] = len(rs)
    return {"versions": [v[0] for v in versions], "methods": methods,
            "protocol": "First alert touching the labelled risk services must fall inside the labelled window; every alert-day "
                        "not touching them counts as a false alert. Same records and observed-day release for every method."}


def labelled_versions(data_dir: Path, exclude: list[Path] | None = None) -> list[tuple[str, Path, dict[str, Any]]]:
    """Every discovered challenge folder that has a sibling `_eval_only/<name>_eval.json` (no fixed version list)."""
    import json

    from .datasets import discover_datasets

    out: list[tuple[str, Path, dict[str, Any]]] = []
    for entry in discover_datasets(data_dir, exclude):
        if entry.get("kind") != "challenge_folder" or not entry.get("compatible"):
            continue
        vdir = Path(data_dir) / entry["path"]
        label = vdir.parent / "_eval_only" / f"{vdir.name}_eval.json"
        if label.exists():
            out.append((entry["id"], vdir, json.loads(label.read_text(encoding="utf-8"))))
    return out
