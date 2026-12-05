"""Evaluation harness & threshold tuner against ground-truth scenario expectations."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .config import AppSettings, ThresholdConfig, get_settings, load_threshold_config
from .replay import ReplayEngine
from .schemas import GroundTruthEntry, Insight, Record


def _match_insight_to_gt(insight: Insight, gt: GroundTruthEntry) -> bool:
    if insight.scenario_id and gt.scenario_id and insight.scenario_id == gt.scenario_id:
        return True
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

    # Check if any unassociated emerging insights fired outside ground-truth scenarios
    matched_gt_ids = {gt.scenario_id for gt in ground_truth}
    for d, ins_list in daily_insights.items():
        for ins in ins_list:
            if ins.status == "emerging" and ins.scenario_id and ins.scenario_id not in matched_gt_ids:
                if not any(_match_insight_to_gt(ins, gt) for gt in ground_truth):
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
