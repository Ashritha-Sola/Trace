"""90K-Scale Stateful Replay Engine coordinating ingestion, Knowledge Graph, Temporal Scoring, Bot, and Audit."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from .audit import AuditLogger
from .bot import ErrorGuidanceBot
from .config import AppSettings, ThresholdConfig, get_settings, load_threshold_config
from .graph import KnowledgeGraph
from .ingestion import load_seeded_store, normalize_entities, normalize_raw_rows, save_seeded_store
from .narrator import GroundedNarrator
from .schemas import EntityMetadata, GraphDiff, GroundTruthEntry, Insight, Record, ReviewActionRequest
from .semantics import SemanticEngine
from .temporal import TemporalEngine


class ReplayEngine:
    """Simulated clock and state container for Risk Radar."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        threshold_cfg: ThresholdConfig | None = None,
        auto_load_store: bool = True,
    ) -> None:
        self.settings = settings or get_settings()
        self.threshold_cfg = threshold_cfg or load_threshold_config()
        self.audit = AuditLogger(self.settings.audit_log_path)
        self.semantic = SemanticEngine(self.settings.embedding_model_name)
        self.kg = KnowledgeGraph(
            semantic_engine=self.semantic,
            semantic_threshold=self.threshold_cfg.thresholds.get("semantic_similarity_min", 0.18),
            rolling_window_days=self.threshold_cfg.rolling_window_days,
        )
        self.temporal = TemporalEngine(self.threshold_cfg)
        self.narrator = GroundedNarrator(self.settings, audit=self.audit)
        self.bot = ErrorGuidanceBot(self.settings, audit=self.audit)

        self.dataset_name: str = "No Dataset"
        self.records: list[Record] = []
        self.records_by_day: dict[int, list[Record]] = defaultdict(list)
        self.entities: list[EntityMetadata] = []
        self.ground_truth: list[GroundTruthEntry] = []
        self.current_day: int = 0
        self.max_day: int = 0
        self.daily_insights: dict[int, list[Insight]] = {}
        self.daily_diffs: dict[int, GraphDiff] = {}
        self.reviews: dict[str, dict[str, Any]] = {}
        self.review_journal: list[dict[str, Any]] = []

        if auto_load_store:
            recs, gt, ents, ds_name = load_seeded_store(
                self.settings.seeded_records_path,
                self.settings.ground_truth_path,
                self.settings.entities_path,
                self.settings.dataset_meta_path,
            )
            if recs or ents:
                self.load_dataset(
                    recs,
                    gt,
                    entities=ents,
                    dataset_name=ds_name,
                    persist=False,
                    log_seed=False,
                )

    def load_dataset(
        self,
        records: list[Record],
        ground_truth: list[GroundTruthEntry] | None = None,
        entities: list[EntityMetadata] | None = None,
        dataset_name: str = "Seeded Dataset",
        clear_existing: bool = True,
        persist: bool = True,
        log_seed: bool = True,
    ) -> dict[str, Any]:
        """Seed or append records and entity catalogue and reset clock to day 0."""
        if clear_existing:
            self.records = sorted(records, key=lambda r: (r.day, r.ts, r.id))
            self.ground_truth = list(ground_truth or [])
            self.entities = list(entities or [])
            self.dataset_name = dataset_name
            self.reviews.clear()
            self.review_journal.clear()
            self.semantic.clear_cache()
            if log_seed:
                self.audit.reset()
        else:
            existing_ids = {r.id for r in self.records}
            new_recs = [r for r in records if r.id not in existing_ids]
            self.records = sorted(self.records + new_recs, key=lambda r: (r.day, r.ts, r.id))
            if ground_truth:
                self.ground_truth = list(ground_truth)
            if entities:
                ent_map = {e.id: e for e in self.entities}
                for e in entities:
                    ent_map[e.id] = e
                self.entities = list(ent_map.values())
            if dataset_name and dataset_name != "Seeded Dataset":
                self.dataset_name = dataset_name

        self.records_by_day.clear()
        for r in self.records:
            self.records_by_day[r.day].append(r)

        self.max_day = max((r.day for r in self.records), default=0)
        self.current_day = 0
        self.kg.load_entity_catalog(self.entities)
        self.kg.reset()
        self.daily_insights.clear()
        self.daily_diffs.clear()

        if persist:
            save_seeded_store(
                self.records,
                self.ground_truth,
                self.settings.seeded_records_path,
                self.settings.ground_truth_path,
                entities=self.entities,
                entities_path=self.settings.entities_path,
                dataset_name=self.dataset_name,
                dataset_meta_path=self.settings.dataset_meta_path,
            )

        if log_seed:
            self.audit.log(
                event_type="SEED_DATASET",
                actor="pyseed",
                payload={
                    "dataset_name": self.dataset_name,
                    "record_count": len(self.records),
                    "entity_count": len(self.entities),
                    "ground_truth_count": len(self.ground_truth),
                    "max_day": self.max_day,
                    "clear_existing": clear_existing,
                },
            )

        return {
            "dataset_name": self.dataset_name,
            "records_loaded": len(self.records),
            "entities_loaded": len(self.entities),
            "ground_truth_loaded": len(self.ground_truth),
            "max_day": self.max_day,
            "current_day": self.current_day,
        }

    def reset_clock(self) -> None:
        self.current_day = 0
        self.kg.reset()
        self.daily_insights.clear()
        self.daily_diffs.clear()

    def step_day(self, log_audit: bool = True) -> int:
        if self.max_day == 0 or self.current_day >= self.max_day:
            return self.current_day

        next_day = self.current_day + 1
        day_recs = self.records_by_day.get(next_day, [])

        if log_audit and day_recs:
            if len(day_recs) <= 100:
                for rec in day_recs:
                    self.audit.log(
                        event_type="INGEST_RECORD",
                        day=next_day,
                        payload={
                            "id": rec.id,
                            "type": rec.type,
                            "severity": rec.severity,
                            "app": rec.app,
                            "control": rec.control,
                        },
                    )
            else:
                self.audit.log(
                    event_type="INGEST_BATCH",
                    day=next_day,
                    payload={
                        "count": len(day_recs),
                        "sample_ids": [r.id for r in day_recs[:10]],
                    },
                )

        diff = self.kg.ingest_day(next_day, day_recs)
        self.daily_diffs[next_day] = diff

        if log_audit:
            self.audit.log(
                event_type="GRAPH_UPDATE",
                day=next_day,
                payload={
                    "added_nodes": len(diff.added_nodes),
                    "added_edges": len(diff.added_edges),
                    "cluster_growth": diff.cluster_growth,
                    "total_nodes": diff.total_nodes,
                    "total_edges": diff.total_edges,
                },
            )

        window = self.threshold_cfg.rolling_window_days
        min_day = max(1, next_day - window + 1)
        window_recs: list[Record] = []
        for d in range(min_day, next_day + 1):
            window_recs.extend(self.records_by_day.get(d, []))

        insights = self.temporal.evaluate_day(
            next_day,
            self.kg,
            window_records=window_recs,
            precomputed_clusters=self.kg._last_clusters,
        )
        for ins in insights:
            guarded = self.narrator.narrate(ins)
            ins.narrative = guarded.narrative
            ins.citation_verified = guarded.verified
            if ins.id in self.reviews:
                ins.review_status = self.reviews[ins.id]["decision"]
                ins.review_notes = self.reviews[ins.id]["notes"]
            if log_audit and ins.status in {"emerging", "ambiguous", "unknown_pattern"}:
                self.audit.log(
                    event_type="REASONING_OUTPUT",
                    day=next_day,
                    payload={
                        "insight_id": ins.id,
                        "status": ins.status,
                        "risk": ins.risk,
                        "confidence": ins.confidence,
                        "evidence_count": ins.evidence_count,
                        "entities": ins.entities,
                    },
                )

        self.daily_insights[next_day] = insights
        self.current_day = next_day
        return self.current_day

    def seek_day(self, target_day: int, log_audit: bool = True) -> int:
        clamped = max(0, min(target_day, self.max_day))
        if clamped < self.current_day:
            self.reset_clock()
        while self.current_day < clamped:
            self.step_day(log_audit=log_audit)
        return self.current_day

    def run_all(self, log_audit: bool = True) -> dict[int, list[Insight]]:
        self.seek_day(self.max_day, log_audit=log_audit)
        return self.daily_insights

    def record_review_action(self, insight_id: str, req: ReviewActionRequest) -> Insight | None:
        target_insight: Insight | None = None
        for insights in self.daily_insights.values():
            for ins in insights:
                if ins.id == insight_id:
                    target_insight = ins
                    break

        ts = datetime.now(timezone.utc).isoformat()
        note = {
            "decision": req.decision,
            "reviewer": req.reviewer,
            "rationale": req.rationale,
            "timestamp": ts,
        }
        entry = self.reviews.setdefault(insight_id, {"decision": req.decision, "notes": []})
        entry["decision"] = req.decision
        entry["notes"].append(note)

        if target_insight is not None:
            target_insight.review_status = req.decision
            target_insight.review_notes = list(entry["notes"])

        self.review_journal.append(
            {
                "insight_id": insight_id,
                "risk": target_insight.risk if target_insight else insight_id,
                "day": target_insight.day if target_insight else self.current_day,
                "decision": req.decision,
                "reviewer": req.reviewer,
                "rationale": req.rationale,
                "timestamp": ts,
            }
        )

        self.audit.log(
            event_type="REVIEWER_ACTION",
            day=target_insight.day if target_insight else self.current_day,
            actor=req.reviewer,
            payload={
                "insight_id": insight_id,
                "decision": req.decision,
                "rationale": req.rationale,
            },
        )
        return target_insight

    def inject_demo_noise(self, day: int | None = None) -> dict[str, Any]:
        target_day = day or max(1, self.current_day)
        uid = len(self.records) + 1
        noise_rows = [
            {
                "id": f"NOISE-{uid}",
                "type": "issue",
                "day": target_day,
                "text": "Minor card gateway timeout alert during archival batch reconciliation",
                "severity": 2,
                "app": f"APP-UNRELATED-{uid}",
                "control": f"CTL-UNRELATED-{uid}",
                "process": f"PRC-UNRELATED-{uid}",
                "bu": "BU-SHARED-SERVICES",
                "scenario_id": "LIVE-NOISE",
            },
            {
                "id": f"NOISE-{uid + 1}",
                "type": "defect",
                "day": target_day,
                "text": "Archival batch reconciliation minor card gateway timeout alert",
                "severity": 2,
                "app": f"APP-ARCHIVE-{uid + 1}",
                "control": f"CTL-ARCHIVE-{uid + 1}",
                "process": f"PRC-ARCHIVE-{uid + 1}",
                "bu": "BU-TREASURY",
                "scenario_id": "LIVE-NOISE",
            },
        ]
        new_recs = normalize_raw_rows(noise_rows)
        self.records.extend(new_recs)
        for r in new_recs:
            self.records_by_day[r.day].append(r)
        self.max_day = max(self.max_day, target_day)
        saved_day = max(self.current_day, target_day)
        self.reset_clock()
        self.seek_day(saved_day, log_audit=True)
        return {"injected": [r.id for r in new_recs], "day": target_day}

    def get_paginated_records(
        self,
        day: int | None = None,
        entity_id: str | None = None,
        artifact_type: str | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        max_d = day if day is not None else self.current_day
        if max_d == 0 and self.max_day > 0:
            max_d = self.max_day

        if entity_id:
            rec_ids = self.kg.entity_record_index.get(entity_id, [])
            pool = [self.kg.records_by_id[rid] for rid in rec_ids if rid in self.kg.records_by_id]
        else:
            pool = [r for r in self.records if r.day <= max_d]

        if artifact_type and artifact_type != "all":
            pool = [r for r in pool if r.type == artifact_type]
        if search:
            q = search.lower().strip()
            pool = [
                r
                for r in pool
                if q in r.id.lower()
                or q in r.text.lower()
                or (r.app and q in r.app.lower())
                or (r.control and q in r.control.lower())
                or (r.process and q in r.process.lower())
            ]

        total = len(pool)
        # Sort newest & highest severity first for rapid analyst triage
        ordered = sorted(pool, key=lambda r: (-r.day, -r.severity, r.id))
        page = [r.model_dump() for r in ordered[offset : offset + limit]]
        return {"total": total, "offset": offset, "limit": limit, "records": page}

    def get_timeline_summary(self) -> list[dict[str, Any]]:
        summary: list[dict[str, Any]] = []
        for d in range(1, self.current_day + 1):
            insights = self.daily_insights.get(d, [])
            diff = self.daily_diffs.get(d)
            day_recs = self.records_by_day.get(d, [])
            emerging = [i for i in insights if i.status == "emerging"]
            ambiguous = [i for i in insights if i.status in {"ambiguous", "unknown_pattern"}]
            suppressed = [i for i in insights if i.status == "none"]
            peak_conf = max((i.confidence for i in insights), default=0.0)
            ts_label = day_recs[0].ts[:10] if day_recs else f"Day {d}"
            summary.append(
                {
                    "day": d,
                    "ts_label": ts_label,
                    "records_ingested": len(day_recs),
                    "emerging_count": len(emerging),
                    "ambiguous_count": len(ambiguous),
                    "suppressed_count": len(suppressed),
                    "peak_confidence": round(peak_conf, 3),
                    "total_nodes": diff.total_nodes if diff else 0,
                    "total_edges": diff.total_edges if diff else 0,
                    "added_nodes": len(diff.added_nodes) if diff else 0,
                    "added_edges": len(diff.added_edges) if diff else 0,
                }
            )
        return summary

    def bot_explain(
        self,
        entity_id: str | None = None,
        insight_id: str | None = None,
        question: str | None = None,
        day: int | None = None,
    ) -> dict[str, Any]:
        target_day = day if day is not None else self.current_day
        if target_day > self.current_day:
            self.seek_day(target_day, log_audit=False)
        insights = self.daily_insights.get(target_day, [])
        return self.bot.explain(
            kg=self.kg,
            insights=insights,
            day=target_day,
            entity_id=entity_id,
            insight_id=insight_id,
            question=question,
        )

    def answer_question(self, question: str, day: int | None = None) -> dict[str, Any]:
        res = self.bot_explain(question=question, day=day)
        return {"answer": res["summary"], "citations": res["citations"], "guidance_steps": res["guidance_steps"]}
