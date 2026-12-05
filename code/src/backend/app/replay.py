"""90K-Scale Stateful Replay Engine coordinating ingestion, Knowledge Graph, Temporal Scoring, Bot, and Audit."""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from .assistant import AssistantService
from .audit import AuditLogger
from .bot import ErrorGuidanceBot
from .config import AppSettings, ThresholdConfig, get_settings, load_threshold_config, load_yaml
from .graph import KnowledgeGraph
from .ingestion import load_seeded_store, normalize_entities, normalize_raw_rows, save_seeded_store
from .narrator import GroundedNarrator
from .schemas import EntityMetadata, GraphDiff, GroundTruthEntry, Insight, Record, ReviewActionRequest
from .semantics import SemanticEngine
from .temporal import TemporalEngine


class ReplayEngine:
    """Simulated clock and state container for Trace."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        threshold_cfg: ThresholdConfig | None = None,
        auto_load_store: bool = True,
        assistant: AssistantService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.assistant = assistant or AssistantService(self.settings)
        self.threshold_cfg = threshold_cfg or load_threshold_config()
        self.audit = AuditLogger(self.settings.audit_log_path)
        self.semantic = SemanticEngine(self.settings.embedding_model_name)
        self.kg = KnowledgeGraph(
            semantic_engine=self.semantic,
            semantic_threshold=self.threshold_cfg.thresholds.get("semantic_similarity_min", 0.18),
            rolling_window_days=self.threshold_cfg.rolling_window_days,
            graph_cfg=self.threshold_cfg.graph,
        )
        self.temporal = TemporalEngine(self.threshold_cfg)
        self.narrator = GroundedNarrator(self.settings, audit=self.audit, assistant=self.assistant)
        self.bot = ErrorGuidanceBot(self.settings, audit=self.audit, assistant=self.assistant)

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
        self.dataset_key: str = ""
        self._persist_state_enabled = False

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
                    restore_reviews=True,
                )
                saved_day = int(self._load_state_store().get(self.dataset_key, {}).get("current_day", 0) or 0)
                self._persist_state_enabled = True
                if saved_day > 0:
                    self.seek_day(saved_day, log_audit=False)

    def load_dataset(
        self,
        records: list[Record],
        ground_truth: list[GroundTruthEntry] | None = None,
        entities: list[EntityMetadata] | None = None,
        dataset_name: str = "Seeded Dataset",
        clear_existing: bool = True,
        persist: bool = True,
        log_seed: bool = True,
        restore_reviews: bool | None = None,
    ) -> dict[str, Any]:
        """Seed or append records and entity catalogue and reset clock to day 0."""
        if clear_existing:
            self.records = sorted(records, key=lambda r: (r.day, r.ts, r.id))
            self.ground_truth = list(ground_truth or [])
            self.entities = list(entities or [])
            self.dataset_name = dataset_name
            self.semantic.clear_cache()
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
        self.semantic.set_taxonomy(self._dataset_risk_themes())
        self.kg.load_entity_catalog(self.entities)
        self.kg.reset()
        self.daily_insights.clear()
        self.daily_diffs.clear()

        # Reviews belong to one dataset (name + record ids); audit log stays append-only (ISS-02 / ISS-03).
        self.dataset_key = self._compute_dataset_key()
        self._persist_state_enabled = persist
        restore = persist if restore_reviews is None else restore_reviews
        saved = self._load_state_store().get(self.dataset_key, {}) if restore else {}
        if clear_existing:
            self.reviews = dict(saved.get("reviews", {}))
            self.review_journal = list(saved.get("journal", []))
        if persist:
            self._persist_state()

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
                    "dataset_key": self.dataset_key,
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

    def _dataset_risk_themes(self) -> dict[str, str]:
        """Risk themes declared by the dataset itself (e.g. risks.csv) extend the configured taxonomy."""
        if not load_yaml(self.settings.config_dir / "failure_modes.yaml").get("include_dataset_risks", True):
            return {}
        return {
            e.name: str(e.extra.get("description", ""))
            for e in self.entities
            if e.type == "risk_theme" and e.name
        }

    def _compute_dataset_key(self) -> str:
        h = hashlib.sha256(self.dataset_name.encode("utf-8"))
        for r in self.records:
            h.update(r.id.encode("utf-8"))
            h.update(b"|")
        return h.hexdigest()[:16]

    @property
    def _state_store_path(self):
        return self.settings.state_dir / "engine_state.json"

    def _load_state_store(self) -> dict[str, Any]:
        try:
            return json.loads(self._state_store_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _persist_state(self) -> None:
        """Persist reviews, review journal and replay clock per dataset (atomic replace)."""
        if not self._persist_state_enabled or not self.dataset_key:
            return
        store = self._load_state_store()
        store[self.dataset_key] = {
            "dataset_name": self.dataset_name,
            "current_day": self.current_day,
            "reviews": self.reviews,
            "journal": self.review_journal,
        }
        path = self._state_store_path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, default=str), encoding="utf-8")
        os.replace(tmp, path)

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
        self._assign_identity(next_day, insights)
        for ins in insights:
            guarded = self.narrator.narrate(ins)
            ins.narrative = guarded.narrative
            ins.citation_verified = guarded.verified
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
        if self.reviews:
            self._apply_reviews()
        return self.current_day

    def _assign_identity(self, day: int, insights: list[Insight]) -> None:
        """Make insight ids unique per day and link each insight to its investigation (hypothesis) identity.

        cluster_id generation is untouched. Two components can share an anchor entity on one day, so later
        duplicates get an "~n" suffix on the insight id only. A hypothesis continues from the previous day
        only with the same cluster_id and shared evidence; positional ids (NOVEL-/NOISE-) additionally need
        a majority overlap, so matching positions alone never link distinct patterns. Gaps start a new one.
        """
        counts: dict[str, int] = defaultdict(int)
        for ins in insights:
            counts[ins.id] += 1
            if counts[ins.id] > 1:
                ins.id = f"{ins.id}~{counts[ins.id]}"

        prev = self.daily_insights.get(day - 1, [])
        pairs: list[tuple[int, int, int]] = []
        for i, ins in enumerate(insights):
            ev = set(ins.evidence)
            for j, p in enumerate(prev):
                if p.cluster_id != ins.cluster_id:
                    continue
                ov = len(ev & set(p.evidence))
                if ov == 0:
                    continue
                if not ins.cluster_id.startswith("CLU-") and ov * 2 < min(len(ev), len(p.evidence)):
                    continue
                pairs.append((ov, i, j))
        linked_new: set[int] = set()
        linked_prev: set[int] = set()
        for _ov, i, j in sorted(pairs, key=lambda t: (-t[0], t[1], t[2])):
            if i in linked_new or j in linked_prev:
                continue
            insights[i].hypothesis_id = prev[j].hypothesis_id
            linked_new.add(i)
            linked_prev.add(j)
        for i, ins in enumerate(insights):
            if i not in linked_new:
                ins.hypothesis_id = "HYP-" + ins.id.removeprefix("INS-")

    @staticmethod
    def _evidence_fingerprint(evidence: list[str]) -> str:
        return hashlib.sha256("|".join(sorted(evidence)).encode()).hexdigest()[:16]

    _PENDING_REVIEW: dict[str, Any] = {
        "review_status": "pending",
        "review_notes": [],
        "review_basis": None,
        "reviewed_insight_id": None,
        "review_retrospective": False,
    }

    def _review_state_map(self, upto_day: int, as_of: int | None = None) -> dict[str, dict[str, Any]]:
        """Review state per insight id for days 1..upto_day, as known on replay day `as_of` (None = all reviews).

        Two clocks: a review applies to its assessment day and later assessments of the same hypothesis_id (never
        earlier days, other hypotheses or a recurrence), and is only *known* from the replay day it was made on
        (`clock_day`). A review whose clock_day is after its assessment day is labelled retrospective. A stored
        review only applies while the assessment still has the evidence the reviewer saw.
        """
        states: dict[str, dict[str, Any]] = {}
        if not self.reviews:
            return states
        prev: dict[str, dict[str, Any]] = {}
        for d in range(1, upto_day + 1):
            cur: dict[str, dict[str, Any]] = {}
            for ins in self.daily_insights.get(d, []):
                st: dict[str, Any] | None = None
                entry = self.reviews.get(ins.id)
                if entry and (entry["hypothesis_id"], entry["evidence_fingerprint"]) == (
                    ins.hypothesis_id,
                    self._evidence_fingerprint(ins.evidence),
                ):
                    notes = [n for n in entry["notes"] if as_of is None or n["clock_day"] <= as_of]
                    if notes:
                        st = {
                            "review_status": notes[-1]["decision"],
                            "review_notes": notes,
                            "review_basis": "direct",
                            "reviewed_insight_id": ins.id,
                            "review_retrospective": notes[-1]["retrospective"],
                        }
                if st is None and prev.get(ins.hypothesis_id, {}).get("review_basis"):
                    st = {**prev[ins.hypothesis_id], "review_basis": "carried_forward"}
                states[ins.id] = cur[ins.hypothesis_id] = st or self._PENDING_REVIEW
            prev = cur
        return states

    def _apply_reviews(self) -> None:
        """Stored insight objects carry the latest known review state (retrospective reviews labelled)."""
        states = self._review_state_map(self.current_day)
        for ins in (i for d in range(1, self.current_day + 1) for i in self.daily_insights.get(d, [])):
            for k, v in states.get(ins.id, self._PENDING_REVIEW).items():
                setattr(ins, k, list(v) if k == "review_notes" else v)

    def dump_insights(self, insights: list[Insight], as_of: int | None) -> list[dict[str, Any]]:
        """Serialize insights with review state as known on replay day `as_of` (clamped to the clock)."""
        as_of = self.current_day if as_of is None else max(0, min(as_of, self.current_day))
        upto = max((i.day for i in insights), default=0)
        states = self._review_state_map(upto, as_of) if self.reviews else {}
        return [{**i.model_dump(), **states.get(i.id, self._PENDING_REVIEW), "review_as_of": as_of} for i in insights]

    def seek_day(self, target_day: int, log_audit: bool = True) -> int:
        clamped = max(0, min(target_day, self.max_day))
        if clamped < self.current_day:
            self.reset_clock()
        while self.current_day < clamped:
            self.step_day(log_audit=log_audit)
        self._persist_state()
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
        if target_insight is None:
            return None  # never store a review that cannot be tied to an exact assessment

        ts = datetime.now(timezone.utc).isoformat()
        note = {
            "decision": req.decision,
            "reviewer": req.reviewer,
            "rationale": req.rationale,
            "timestamp": ts,
            "assessment_day": target_insight.day,
            "clock_day": self.current_day,
            "retrospective": self.current_day > target_insight.day,
        }
        # Snapshot of exactly what the reviewer assessed; review state is metadata and never alters scores
        snapshot = {
            "hypothesis_id": target_insight.hypothesis_id,
            "cluster_id": target_insight.cluster_id,
            "assessment_day": target_insight.day,
            "clock_day": self.current_day,
            "status_at_review": target_insight.status,
            "confidence_at_review": target_insight.confidence,
            "evidence_at_review": list(target_insight.evidence),
            "evidence_fingerprint": self._evidence_fingerprint(target_insight.evidence),
        }
        entry = self.reviews.setdefault(insight_id, {"decision": req.decision, "notes": []})
        entry.update(snapshot)
        entry["decision"] = req.decision
        entry["notes"].append(note)
        self._apply_reviews()

        self.review_journal.append(
            {
                "insight_id": insight_id,
                "risk": target_insight.risk,
                "day": target_insight.day,
                "decision": req.decision,
                "reviewer": req.reviewer,
                "rationale": req.rationale,
                "timestamp": ts,
                "retrospective": note["retrospective"],
                **snapshot,
            }
        )
        self._persist_state()

        self.audit.log(
            event_type="REVIEWER_ACTION",
            day=target_insight.day,
            actor=req.reviewer,
            payload={
                "insight_id": insight_id,
                "hypothesis_id": target_insight.hypothesis_id,
                "decision": req.decision,
                "rationale": req.rationale,
                "evidence_fingerprint": snapshot["evidence_fingerprint"],
            },
        )
        return target_insight

    def get_review_journal(self, day: int | None = None) -> list[dict[str, Any]]:
        """Newest first; with `day`, only reviews actually made by that replay day (no future decisions)."""
        entries = self.review_journal if day is None else [r for r in self.review_journal if r["clock_day"] <= day]
        return list(reversed(entries))

    def inject_demo_noise(self, day: int | None = None) -> dict[str, Any]:
        target_day = day or max(1, self.current_day)
        existing = {r.id for r in self.records}
        uid = len(self.records) + 1
        while f"NOISE-{uid}" in existing or f"NOISE-{uid + 1}" in existing:
            uid += 2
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
        # Never return evidence beyond the replay clock once replay has started
        if self.current_day > 0:
            max_d = min(max_d, self.current_day)

        if entity_id:
            rec_ids = self.kg.entity_record_index.get(entity_id, [])
            pool = [
                self.kg.records_by_id[rid]
                for rid in rec_ids
                if rid in self.kg.records_by_id and self.kg.records_by_id[rid].day <= max_d
            ]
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

    def get_hypothesis_history(self, cluster_id: str, day: int | None = None) -> dict[str, Any] | None:
        """Progression of one hypothesis built from stored daily snapshots (no replay recomputation).

        Only snapshots up to min(day, current_day) are read, so no future assessment can leak in.
        Identity: CLU-* ids are anchored on an entity and stable across days; NOVEL-*/NOISE-* ids are
        positional per day, so continuity is reported via evidence overlap rather than assumed.
        """
        horizon = self.current_day if day is None else max(0, min(day, self.current_day))
        weights = self.threshold_cfg.weights
        thresholds = self.threshold_cfg.thresholds
        # A HYP-* id selects exactly one investigation lineage; a cluster_id lists all its episodes
        hyp_id = cluster_id if cluster_id.startswith("HYP-") else None
        anchored = cluster_id.startswith("CLU-")
        rstates = self._review_state_map(horizon, as_of=horizon)

        points: list[dict[str, Any]] = []
        prev: Insight | None = None
        prev_day = 0
        for d in range(1, horizon + 1):
            day_ins = self.daily_insights.get(d, [])
            if hyp_id:
                cands = [i for i in day_ins if i.hypothesis_id == hyp_id]
                if cands:
                    cluster_id, anchored = cands[0].cluster_id, cands[0].cluster_id.startswith("CLU-")
            else:
                cands = [i for i in day_ins if i.cluster_id == cluster_id]
            if not cands:
                continue
            prev_ev = set(prev.evidence) if prev else set()
            prev_hyp = prev.hypothesis_id if prev else None
            # Same-day duplicates (two components sharing an anchor): follow the continuing hypothesis, then evidence
            ins = max(
                cands,
                key=lambda i: (i.hypothesis_id == prev_hyp, len(set(i.evidence) & prev_ev), i.confidence, i.evidence_count),
            )
            ev = set(ins.evidence)
            overlap = len(ev & prev_ev)
            if prev is None:
                continuity = "first"
            elif d != prev_day + 1:
                continuity = "recurrence"
            elif ins.hypothesis_id != prev_hyp:
                continuity = "evidence_break"
            else:
                continuity = "continuous"

            bd = ins.confidence_breakdown.model_dump()
            contributions = {k: round(w * bd.get(k, 0.0), 4) for k, w in weights.items()}
            penalties = {k: bd[k] for k in ("contradiction_penalty", "incompleteness_penalty", "delay_penalty")}
            reconstructed = round(max(0.0, min(1.0, sum(contributions.values()) - sum(penalties.values()))), 3)
            day_recs = self.records_by_day.get(d, [])

            points.append(
                {
                    "day": d,
                    "ts_label": day_recs[0].ts[:10] if day_recs else f"Day {d}",
                    "insight_id": ins.id,
                    "status": ins.status,
                    "confidence": ins.confidence,
                    "confidence_breakdown": bd,
                    "contributions": contributions,
                    "penalties": penalties,
                    # Noise-suppression insights use a separate similarity score, not the weighted model
                    "score_model": "weighted" if abs(reconstructed - ins.confidence) <= 0.01 else "other",
                    "evidence_count": ins.evidence_count,
                    "evidence": ins.evidence,
                    "evidence_added": sorted(ev - prev_ev) if prev else sorted(ev),
                    "evidence_dropped": sorted(prev_ev - ev),
                    "evidence_overlap_prev": overlap,
                    "entities": ins.entities,
                    "objectives_exposed": ins.objectives_exposed,
                    "blast_radius": ins.blast_radius,
                    "counter_evidence": ins.counter_evidence,
                    "open_questions": ins.open_questions,
                    "detection_window": ins.detection_window,
                    "why_it_matters": ins.why_it_matters,
                    "why_not": ins.why_not,
                    "trajectory_projection": ins.trajectory_projection,
                    "novelty": ins.novelty,
                    "citation_verified": ins.citation_verified,
                    "hypothesis_id": ins.hypothesis_id,
                    # Review state as known on the horizon day (reviews made later are excluded)
                    **{k: v for k, v in rstates.get(ins.id, self._PENDING_REVIEW).items() if k != "review_notes"},
                    "continuity": continuity,
                    "same_day_instances": len(cands),
                    "alternate_insight_ids": [c.id for c in cands if c is not ins],
                }
            )
            prev, prev_day = ins, d

        if not points:
            return None

        episodes: list[dict[str, int]] = []
        status_changes: list[dict[str, Any]] = []
        for i, p in enumerate(points):
            if i == 0 or p["continuity"] in {"recurrence", "evidence_break"}:
                episodes.append({"start_day": p["day"], "end_day": p["day"]})
            else:
                episodes[-1]["end_day"] = p["day"]
            if i > 0 and p["status"] != points[i - 1]["status"]:
                status_changes.append({"day": p["day"], "from": points[i - 1]["status"], "to": p["status"]})
        peak = max(points, key=lambda p: (p["confidence"], -p["day"]))
        latest = points[-1]
        return {
            "cluster_id": cluster_id,
            "hypothesis_id": hyp_id,
            "horizon_day": horizon,
            "identity_basis": "hypothesis_lineage" if hyp_id else ("anchor_entity" if anchored else "positional"),
            "identity_note": (
                "Single investigation lineage: consecutive days with continuing evidence."
                if hyp_id
                else "Stable id anchored on an entity; gaps indicate recovery and recurrence."
                if anchored
                else "Positional id assigned per day; continuity is shown by evidence overlap, not assumed."
            ),
            "hypothesis_ids": list(dict.fromkeys(p["hypothesis_id"] for p in points)),
            "first_seen_day": points[0]["day"],
            "last_seen_day": latest["day"],
            "present_on_horizon": latest["day"] == horizon,
            "days_present": len(points),
            "episodes": episodes,
            "first_emerging_day": next((p["day"] for p in points if p["status"] == "emerging"), None),
            "peak": {"day": peak["day"], "confidence": peak["confidence"], "status": peak["status"]},
            "latest_status": latest["status"],
            "confidence_change": round(latest["confidence"] - points[-2]["confidence"], 3) if len(points) > 1 else None,
            "status_changes": status_changes,
            "weights": dict(weights),
            "thresholds": {
                "emerging": thresholds.get("emerging_threshold"),
                "ambiguous": thresholds.get("ambiguous_threshold"),
            },
            "points": points,
        }

    def bot_explain(
        self,
        entity_id: str | None = None,
        insight_id: str | None = None,
        question: str | None = None,
        day: int | None = None,
    ) -> dict[str, Any]:
        target_day = min(day if day is not None else self.current_day, self.current_day)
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

    def chat(
        self,
        messages: list[dict[str, str]],
        day: int | None = None,
        insight_id: str | None = None,
        entity_id: str | None = None,
    ) -> dict[str, Any]:
        target_day = day if day is not None else self.current_day
        # Chat never advances the replay clock: it only reads days that were already processed.
        target_day = max(0, min(target_day, self.current_day))
        insights = self.daily_insights.get(target_day, [])
        res = self.bot.chat(self.kg, insights, target_day, messages, insight_id=insight_id, entity_id=entity_id)
        res["day"] = target_day
        return res
