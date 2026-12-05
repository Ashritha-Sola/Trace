"""90K-Scale Temporal Reasoning, Unknown-Pattern Routing, and Three-State Decision Engine."""

from __future__ import annotations

import re
from typing import Sequence

import numpy as np

from .config import ThresholdConfig, load_threshold_config
from .graph import ClusterCandidate, KnowledgeGraph
from .schemas import ConfidenceBreakdown, Insight, InsightStatus, Record, TimelineEvent


CONTRADICTION_STATUS_TOKENS = {
    "pass",
    "passed",
    "mitigated",
    "resolved",
    "closed_no_issue",
    "no_issue",
    "remediated",
    "normal",
    "false_positive",
    "contradicted",
}

CONTRADICTION_TEXT_PATTERNS = re.compile(
    r"\b(passed re-test|re-?test passed|no defect found|false positive|mitigated|fully resolved|within normal threshold|control effective)\b",
    re.IGNORECASE,
)


class TemporalEngine:
    """Evaluates evolving graph clusters day-by-day over a rolling window."""

    def __init__(self, config: ThresholdConfig | None = None) -> None:
        self.cfg = config or load_threshold_config()

    def evaluate_day(
        self,
        day: int,
        kg: KnowledgeGraph,
        window_records: list[Record] | None = None,
        precomputed_clusters: list[ClusterCandidate] | None = None,
    ) -> list[Insight]:
        """Score all candidate clusters, noise groups, and unknown patterns for day `day`."""
        window = self.cfg.rolling_window_days
        min_day = max(1, day - window + 1)

        if window_records is None:
            window_records = [r for d in range(min_day, day + 1) for r in kg._records_by_day.get(d, [])]
        if not window_records:
            return []

        clusters = precomputed_clusters if precomputed_clusters is not None else kg.get_candidate_clusters(window_records)
        c = self.cfg
        insights: list[Insight] = []
        covered_sets: list[set[str]] = []

        for cluster in clusters:
            if len(cluster.records) < 2:
                continue
            insight = self._score_cluster(day=day, min_day=min_day, cluster=cluster, kg=kg)
            insights.append(insight)
            covered_sets.append(set(cluster.record_ids))

        # Suppress & explain textually similar noise with NO structural graph links
        noise_groups = kg.find_noise_candidates(window_records)
        for idx, (noise_recs, avg_sim) in enumerate(noise_groups):
            noise_ids = [r.id for r in noise_recs]
            if any(set(noise_ids).issubset(cset) for cset in covered_sets):
                continue
            entities = sorted(
                {val for r in noise_recs for val in (r.app, r.control, r.process, r.bu) if val}
            )
            risk_label, _ = kg.semantic.infer_failure_mode(noise_recs)
            timeline = [
                TimelineEvent(
                    day=r.day,
                    ts=r.ts,
                    record_id=r.id,
                    type=r.type,
                    severity=r.severity,
                    summary=r.text,
                    entities=[e for e in (r.app, r.control, r.process, r.bu) if e],
                )
                for r in sorted(noise_recs, key=lambda x: (x.day, x.id))[:20]
            ]
            insights.append(
                Insight(
                    id=f"INS-D{day}-NOISE-{idx + 1}",
                    status="none",
                    risk=f"Unlinked Signal Cluster ({risk_label})",
                    day=day,
                    cluster_id=f"NOISE-{idx + 1}",
                    confidence=round(
                        min(c.s("noise_confidence_cap", 0.25), avg_sim * c.s("noise_similarity_scale", 0.3)), 3
                    ),
                    confidence_breakdown=ConfidenceBreakdown(
                        volume=round(min(1.0, len(noise_recs) / c.s("volume_saturation", 5)), 3),
                        source_diversity=round(min(1.0, len({r.type for r in noise_recs}) / c.s("diversity_saturation", 4)), 3),
                        graph_connectedness=0.0,
                    ),
                    entities=entities,
                    evidence=noise_ids[:50],
                    evidence_count=len(noise_ids),
                    graph_path=[],
                    graph_path_detailed=[],
                    timeline=timeline,
                    open_questions=[],
                    why_not=(
                        f"{len(noise_recs)} records ({', '.join(noise_ids[:6])}) showed semantic similarity "
                        f"{avg_sim:.2f}, but share 0 applications, controls, processes, or failure modes "
                        f"in the Knowledge Graph — suppressed as uncorrelated noise."
                    ),
                )
            )

        # Novel / unknown pattern discovery (Louvain communities outside known hybrid clusters)
        novel_min = int(self.cfg.novelty.get("min_community_size", 3))
        novel_clusters = kg.detect_novel_communities(
            window_records=window_records,
            known_cluster_record_sets=covered_sets,
            min_community_size=novel_min,
        )
        for n_cluster in novel_clusters:
            n_insight = self._score_cluster(day=day, min_day=min_day, cluster=n_cluster, kg=kg)
            n_insight.novelty = True
            # Novel Louvain discoveries are always routed for human review rather than autonomous emerging alerts
            if n_insight.status != "none" and n_insight.confidence >= self.cfg.novelty.get("min_confidence", 0.25):
                n_insight.status = "unknown_pattern"
                n_insight.open_questions.append(
                    "Unknown cross-entity pattern detected outside standard rules; human analyst should verify "
                    "and classify as Monitoring, Resolved, or Not really faulty."
                )
            insights.append(n_insight)

        priority = {"emerging": 0, "ambiguous": 1, "unknown_pattern": 2, "none": 3}
        insights.sort(key=lambda ins: (priority[ins.status], -ins.confidence, ins.id))
        return insights

    def _score_cluster(
        self,
        day: int,
        min_day: int,
        cluster: ClusterCandidate,
        kg: KnowledgeGraph,
    ) -> Insight:
        all_recs = cluster.records
        # Pass / mitigation / resolution records are counter-evidence, never corroboration (ISS-06).
        failing = [r for r in all_recs if not self._is_pass(r)]
        recs = failing or list(all_recs)
        window_len = max(1, day - min_day + 1)
        c = self.cfg

        volume_score = min(1.0, len(recs) / c.s("volume_saturation", 5))
        distinct_types = {r.type for r in recs}
        diversity_score = min(1.0, len(distinct_types) / c.s("diversity_saturation", 4))

        days_arr = np.array([r.day for r in recs], dtype=float)
        sevs_arr = np.array([r.severity for r in recs], dtype=float)
        avg_sev = float(np.mean(sevs_arr))
        avg_sev_norm = avg_sev / c.s("severity_scale", 5)
        if len(recs) >= 2 and np.ptp(days_arr) > 0:
            slope = float(np.polyfit(days_arr, sevs_arr, 1)[0])
            slope_norm = max(
                0.0, min(1.0, (slope + c.s("severity_slope_offset", 0.5)) / c.s("severity_slope_range", 1.5))
            )
        else:
            slope_norm = 0.5  # no trend measurable from a single day: neutral midpoint
        slope_w = c.s("severity_slope_weight", 0.55)
        severity_trend_score = round(min(1.0, slope_w * slope_norm + (1.0 - slope_w) * avg_sev_norm), 3)

        active_days = sorted({r.day for r in recs})
        persistence_score = min(
            1.0, len(active_days) / min(c.s("persistence_saturation", 4), float(max(2, window_len)))
        )
        connectedness_score = cluster.connectedness

        mid_day = min_day + (day - min_day) / 2.0
        first_half = sum(1 for r in recs if r.day <= mid_day)
        second_half = sum(1 for r in recs if r.day > mid_day)
        if first_half == 0:
            accel_score = c.s("acceleration_new_burst", 0.7) if second_half >= 2 else c.s("acceleration_new_single", 0.4)
        else:
            accel_score = min(1.0, max(0.0, (second_half / first_half) / c.s("acceleration_ratio_saturation", 2)))

        contradiction_reasons, contradiction_ratio, contradiction_notes = self._detect_contradictions(
            all_recs, kg, c.s("contradiction_high_severity", 3.0), c.s("contradiction_ratio_divisor", 0.5)
        )
        avg_completeness = float(np.mean([r.completeness for r in recs]))
        incompleteness_ratio = max(0.0, 1.0 - avg_completeness)
        delayed_ratio = sum(1 for r in recs if r.delayed) / len(recs)

        p_cfg = self.cfg.penalties
        c_pen = round(contradiction_ratio * p_cfg.get("contradiction_weight", 0.35), 3)
        i_pen = round(incompleteness_ratio * p_cfg.get("incompleteness_weight", 0.25), 3)
        d_pen = round(delayed_ratio * p_cfg.get("delay_weight", 0.15), 3)

        w = self.cfg.weights
        raw_score = (
            w.get("volume", 0.22) * volume_score
            + w.get("source_diversity", 0.22) * diversity_score
            + w.get("severity_trend", 0.18) * severity_trend_score
            + w.get("persistence", 0.18) * persistence_score
            + w.get("graph_connectedness", 0.12) * connectedness_score
            + w.get("acceleration", 0.08) * accel_score
        )
        confidence = round(max(0.0, min(1.0, raw_score - c_pen - i_pen - d_pen)), 3)

        breakdown = ConfidenceBreakdown(
            volume=round(volume_score, 3),
            source_diversity=round(diversity_score, 3),
            severity_trend=severity_trend_score,
            persistence=round(persistence_score, 3),
            graph_connectedness=round(connectedness_score, 3),
            acceleration=round(accel_score, 3),
            contradiction_penalty=c_pen,
            incompleteness_penalty=i_pen,
            delay_penalty=d_pen,
        )

        t_cfg = self.cfg.thresholds
        em_thresh = t_cfg.get("emerging_threshold", 0.65)
        amb_thresh = t_cfg.get("ambiguous_threshold", 0.38)
        min_div = int(t_cfg.get("min_source_diversity", 2))
        min_pers = int(t_cfg.get("min_persistence_days", 2))
        min_recs = int(t_cfg.get("min_cluster_records", 3))

        has_contradiction = len(contradiction_reasons) > 0
        failing_days = {r.day for r in failing}
        fail_sev = (sum(r.severity for r in failing) / len(failing)) if failing else 0.0
        has_concern = len(failing_days) >= 2 and (
            len(failing) >= min_recs or (len(failing) >= 2 and fail_sev >= c.s("contradiction_high_severity", 3.0))
        )
        incomplete_gate = c.s("incomplete_ratio_gate", 0.25)
        has_missing_data = incompleteness_ratio > incomplete_gate or delayed_ratio > c.s("delayed_ratio_gate", 0.33)
        meets_structural_gates = (
            len(distinct_types) >= min_div
            and len(active_days) >= min_pers
            and len(recs) >= min_recs
            and len(cluster.shared_entities) >= 1
        )

        risk_label, fm_sim = kg.semantic.infer_failure_mode(recs)
        open_questions: list[str] = []
        why_not: str | None = None
        status: InsightStatus

        if not has_concern:
            status = "none"
            why_not = (
                f"Insufficient failing evidence to raise a concern: {len(failing)} failing record(s) on "
                f"{len(failing_days)} day(s) (need ≥2 days and ≥{min_recs} records, or ≥2 records averaging severity ≥3); "
                f"{len(all_recs) - len(failing)} pass/resolution record(s) are counter-evidence, not corroboration."
            )
        elif (
            confidence >= em_thresh
            and meets_structural_gates
            and avg_sev >= c.s("emerging_min_avg_severity", 2.6)
            and not has_contradiction
            and not has_missing_data
        ):
            status = "emerging"
        elif confidence >= amb_thresh or (
            raw_score >= amb_thresh and len(cluster.shared_entities) >= 1 and (has_contradiction or has_missing_data)
        ):
            status = "ambiguous"
            if has_contradiction:
                open_questions.extend(contradiction_reasons)
            if incompleteness_ratio > incomplete_gate:
                incomplete_ids = [r.id for r in recs if r.completeness < c.s("incomplete_record_cutoff", 0.8)][:8]
                open_questions.append(
                    f"Incomplete entity/context metadata on {', '.join(incomplete_ids)} "
                    f"(avg completeness {avg_completeness:.0%}) — confirm affected application/control scope."
                )
            if delayed_ratio > 0.0:
                delayed_ids = [r.id for r in recs if r.delayed][:8]
                open_questions.append(
                    f"Delayed signal arrival flagged for {', '.join(delayed_ids)} — verify whether intermediate events are still pending."
                )
            if not meets_structural_gates:
                open_questions.append(
                    f"Pattern currently spans {len(distinct_types)} artifact type(s) across {len(active_days)} day(s); "
                    "awaiting corroborating cross-source evidence before confirming emergence."
                )
            if not open_questions:
                open_questions.append(
                    f"Confidence ({confidence:.2f}) is in the ambiguous band [{amb_thresh:.2f}, {em_thresh:.2f}); "
                    "human risk analyst verification recommended."
                )
        elif (
            len(recs) >= min_recs
            and (avg_sev >= c.s("unknown_min_avg_severity", 3.2) or fm_sim < c.s("unknown_max_fm_similarity", 0.12))
            and len(cluster.shared_entities) >= 1
        ):
            # Unknown / unclassified operational anomaly routed to human review
            status = "unknown_pattern"
            open_questions.append(
                f"Unclassified pattern ({len(recs)} linked records, avg severity {avg_sev:.1f}) did not match "
                "standard emergence thresholds or known failure modes — verify and triage as Monitoring, Resolved, or Not really faulty."
            )
        else:
            status = "none"
            reasons = []
            if confidence < amb_thresh:
                reasons.append(f"confidence {confidence:.2f} below threshold {amb_thresh:.2f}")
            if len(distinct_types) < min_div:
                reasons.append(f"only {len(distinct_types)} source type(s) (< {min_div})")
            if len(active_days) < min_pers:
                reasons.append(f"only {len(active_days)} active day(s) (< {min_pers})")
            if len(recs) < min_recs:
                reasons.append(f"only {len(recs)} linked record(s) (< {min_recs})")
            why_not = "Insufficient evidence for emergence: " + "; ".join(reasons) + "."

        blast_radius = kg.get_blast_radius(cluster.shared_entities, max_hops=2)
        objectives_exposed = sorted(
            {
                node
                for node in (cluster.shared_entities + blast_radius)
                if kg.graph.has_node(node) and kg.graph.nodes[node].get("node_type") == "objective"
            }
        )

        # Section 7 Expected Prototype Output fields
        first_sig_day = min(active_days) if active_days else day
        detection_window = f"Day {day} (accumulated Days {first_sig_day}–{day})"
        counter_evidence = list(contradiction_reasons) + contradiction_notes
        counter_evidence.extend(
            self._context_explanations(list(cluster.shared_entities) + [r.app for r in all_recs if r.app], day, min_day, kg)
        )
        if delayed_ratio > 0:
            counter_evidence.append(f"{sum(1 for r in recs if r.delayed)}/{len(recs)} signals had delayed observation timestamps.")
        if incompleteness_ratio > incomplete_gate:
            counter_evidence.append(f"Average metadata completeness is {avg_completeness:.0%}.")

        obj_names = [
            kg.graph.nodes[o].get("name", o) for o in objectives_exposed if kg.graph.has_node(o)
        ]
        if status == "emerging":
            why_it_matters = (
                f"Persistent multi-domain degradation across {len(distinct_types)} source types over {len(active_days)} active days "
                f"threatens {', '.join(obj_names) if obj_names else ', '.join(cluster.shared_entities[:2])}."
            )
            suggested_next_step = (
                f"Inspect correlated records {', '.join(r.id for r in recs[:4])} on {cluster.shared_entities[0]} "
                f"and verify downstream impact on {', '.join(blast_radius[:3]) or 'linked services'}."
            )
        elif status in {"ambiguous", "unknown_pattern"}:
            why_it_matters = (
                f"Signals on {', '.join(cluster.shared_entities[:2])} show developing exposure (conf={confidence:.2f}), "
                f"but counter-evidence or missing context prevents autonomous confirmation."
            )
            suggested_next_step = open_questions[0] if open_questions else "Review contradictory records and triage as Monitoring, Resolved, or Not really faulty."
        else:
            why_it_matters = "Cluster did not reach material emergence thresholds."
            suggested_next_step = "No action required unless additional corroborating signals arrive."

        trajectory_projection: str | None = None
        if status in {"ambiguous", "unknown_pattern", "none"} and len(active_days) >= 2 and confidence < em_thresh:
            daily_rate = confidence / max(1, len(active_days))
            if daily_rate > c.s("projection_min_daily_rate", 0.05):
                days_needed = max(1, int(np.ceil((em_thresh - confidence) / daily_rate)))
                trajectory_projection = (
                    f"At current accumulation rate (+{daily_rate:.2f}/active day), "
                    f"cluster would cross emerging threshold ({em_thresh:.2f}) in ~{days_needed} day(s) if signals persist."
                )

        # Keep bounded representative evidence/timeline for 90K scalability while preserving exact count
        rep_recs = (
            all_recs
            if len(all_recs) <= 25
            else (all_recs[:8] + sorted(all_recs, key=lambda x: -x.severity)[:9] + all_recs[-8:])
        )
        seen_tl: set[str] = set()
        dedup_rep: list[Record] = []
        for r in rep_recs:
            if r.id not in seen_tl:
                seen_tl.add(r.id)
                dedup_rep.append(r)

        timeline = [
            TimelineEvent(
                day=r.day,
                ts=r.ts,
                record_id=r.id,
                type=r.type,
                severity=r.severity,
                summary=r.text,
                entities=[e for e in (r.app, r.control, r.process, r.bu, r.objective) if e],
            )
            for r in sorted(dedup_rep, key=lambda x: (x.day, x.id))
        ]

        return Insight(
            id=f"INS-D{day}-{cluster.cluster_id}",
            status=status,
            risk=risk_label,
            day=day,
            cluster_id=cluster.cluster_id,
            confidence=confidence,
            confidence_breakdown=breakdown,
            entities=cluster.shared_entities,
            evidence=[r.id for r in dedup_rep] if len(all_recs) > 50 else [r.id for r in all_recs],
            evidence_count=len(all_recs),
            graph_path=cluster.graph_path,
            graph_path_detailed=cluster.graph_path_detailed,
            timeline=timeline,
            open_questions=open_questions,
            counter_evidence=counter_evidence,
            detection_window=detection_window,
            why_it_matters=why_it_matters,
            suggested_next_step=suggested_next_step,
            why_not=why_not,
            trajectory_projection=trajectory_projection,
            blast_radius=blast_radius,
            objectives_exposed=objectives_exposed,
        )

    @staticmethod
    def _is_pass(r: Record) -> bool:
        status_norm = (r.status or "").strip().lower()
        return status_norm in CONTRADICTION_STATUS_TOKENS or bool(CONTRADICTION_TEXT_PATTERNS.search(r.text))

    @staticmethod
    def _context_explanations(entities: Sequence[str], day: int, min_day: int, kg: KnowledgeGraph) -> list[str]:
        """Changes/releases or business events on the same services inside the window (observed by `day`)."""
        notes: list[str] = []
        for eid in sorted(set(entities)):
            cat = kg.entity_catalog.get(eid)
            for ev in (cat.extra.get("context_events", []) if cat else []):
                if min_day <= ev["day"] <= day:
                    notes.append(f"Alternative explanation: {ev['id']} ({ev['label']}) on {eid}, Day {ev['day']}: {ev['text']}")
        return notes[:4]

    @classmethod
    def _detect_contradictions(
        cls, recs: Sequence[Record], kg: KnowledgeGraph, high_severity: float = 3.0, ratio_divisor: float = 0.5
    ) -> tuple[list[str], float, list[str]]:
        """Active contradictions (block a definitive conclusion) and explanatory notes (do not)."""
        reasons: list[str] = []
        notes: list[str] = []
        rec_ids = {r.id for r in recs}
        contradicting_count = 0
        failing = [o for o in recs if o.severity >= high_severity and not cls._is_pass(o)]

        def related(a: Record, b: Record) -> bool:
            return bool((a.control and a.control == b.control) or (a.app and a.app == b.app))

        for r in recs[:400]:
            if r.contradicts and r.contradicts in rec_ids:
                contradicting_count += 1
                reasons.append(
                    f"Record {r.id} explicitly contradicts/mitigates {r.contradicts} — confirm true operational status."
                )
            if kg.graph.has_node(r.id):
                for nbr in kg.graph.neighbors(r.id):
                    if nbr in rec_ids and r.id < nbr and kg.graph[r.id][nbr].get("relation") == "CONTRADICTS":
                        reasons.append(f"Contradictory link between {r.id} and {nbr} requires human reconciliation.")
            if not cls._is_pass(r):
                continue
            label = r.status or r.text[:60]
            prior = [f for f in failing if related(f, r) and f.day <= r.day]
            if not prior:
                notes.append(
                    f"{r.id} ('{label}', Day {r.day}) predates the failing evidence on the same scope; treated as prior state, not counter-evidence."
                )
                continue
            later = [f for f in failing if related(f, r) and f.day > r.day]
            if later:
                notes.append(
                    f"{r.id} ('{label}', Day {r.day}) was superseded by later failing evidence on the same scope "
                    f"({', '.join(f.id for f in later[:3])})."
                )
                continue
            contradicting_count += 1
            reasons.append(
                f"Record {r.id} indicates pass/mitigation ('{label}') on Day {r.day} after failing evidence "
                f"({', '.join(f.id for f in prior[-3:])}) and nothing newer has failed — confirm true operational status."
            )

        dedup_reasons = list(dict.fromkeys(reasons))[:10]
        ratio = min(1.0, contradicting_count / max(1, len(recs) * ratio_divisor)) if dedup_reasons else 0.0
        return dedup_reasons, ratio, list(dict.fromkeys(notes))[:5]
