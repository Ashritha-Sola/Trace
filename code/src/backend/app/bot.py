"""AI Error-Guidance Assistant: reads segregated entity errors & hypotheses and guides the human analyst."""

from __future__ import annotations

from typing import Any

from .assistant import AssistantService
from .audit import AuditLogger
from .config import AppSettings
from .graph import KnowledgeGraph
from .narrator import GroundedNarrator
from .schemas import Insight


class ErrorGuidanceBot:
    """Grounded AI assistant that reads entity errors/insights and provides actionable investigation guidance."""

    def __init__(
        self, settings: AppSettings, audit: AuditLogger | None = None, assistant: AssistantService | None = None
    ) -> None:
        self.settings = settings
        self.audit = audit
        self.assistant = assistant or AssistantService(settings)

    def explain(
        self,
        kg: KnowledgeGraph,
        insights: list[Insight],
        day: int,
        entity_id: str | None = None,
        insight_id: str | None = None,
        question: str | None = None,
    ) -> dict[str, Any]:
        """Analyze segregated entity errors or an insight and return grounded guidance + next actions."""
        if not kg.records_by_id:
            return {
                "title": "No Active Signals",
                "summary": "No dataset has been seeded yet. Seed records via pyseed.py or the '+' button to analyze errors.",
                "error_breakdown": [],
                "guidance_steps": ["Seed a CSV, JSON, ZIP, or challenges.txt dataset."],
                "recommended_triage": "pending",
                "citations": [],
                "citation_verified": True,
            }

        target_insight: Insight | None = None
        if insight_id:
            target_insight = next((i for i in insights if i.id == insight_id), None)

        entity_detail = kg.get_entity_detail(entity_id, max_day=day) if entity_id else None

        if entity_detail is None and target_insight is None:
            # Answer general question or summarize highest-priority risk
            return self._explain_general(kg, insights, day, question)

        if entity_detail is not None:
            related_ins = [
                i
                for i in insights
                if entity_id in i.entities or entity_id in i.blast_radius or entity_id in i.objectives_exposed
            ]
            allowed_ids = {entity_detail["id"]}
            allowed_ids.update(entity_detail["potential_reach"])
            for obs in entity_detail["recent_observations"]:
                allowed_ids.add(obs["id"])
            for ins in related_ins:
                allowed_ids.update(ins.evidence)
                allowed_ids.update(ins.entities)

            guidance = self._build_entity_guidance(entity_detail, related_ins, question)
            if self.assistant.llm_available():
                llm_summary = self._optional_llm_guidance(guidance["summary"], entity_detail, related_ins, question, allowed_ids)
                if llm_summary:
                    checked = GroundedNarrator.verify_citations(llm_summary, allowed_ids, fallback=guidance["summary"])
                    guidance["summary"] = checked.narrative
                    guidance["citation_verified"] = checked.verified
            return guidance

        assert target_insight is not None
        allowed_ids = set(target_insight.evidence) | set(target_insight.entities) | set(target_insight.blast_radius)
        guidance = self._build_insight_guidance(target_insight, question)
        if self.assistant.llm_available():
            llm_summary = self._optional_llm_guidance(guidance["summary"], None, [target_insight], question, allowed_ids)
            if llm_summary:
                checked = GroundedNarrator.verify_citations(llm_summary, allowed_ids, fallback=guidance["summary"])
                guidance["summary"] = checked.narrative
                guidance["citation_verified"] = checked.verified
        return guidance

    @staticmethod
    def _build_entity_guidance(
        detail: dict[str, Any],
        related_ins: list[Insight],
        question: str | None,
    ) -> dict[str, Any]:
        eid = detail["id"]
        ename = detail["name"]
        obs = detail["recent_observations"]
        top_ids = [o["id"] for o in obs[:5]]
        by_type = detail["errors_by_type"]
        reach = detail["potential_reach"]

        if detail["error_count"] == 0:
            summary = (
                f"Entity [{eid}] ({ename}, criticality={detail['criticality']}) currently has 0 adverse error "
                f"observations recorded, with {detail['potential_reach_count']} connected downstream/upstream entities "
                f"within 2 catalogue hops."
            )
            steps = [
                f"Verify upstream/downstream dependencies for [{eid}] ({', '.join(reach[:5]) or 'none'}).",
                "No error remediation required unless new signals arrive in later simulated days.",
            ]
            triage = "not_faulty"
        else:
            type_desc = ", ".join(f"{k}={v}" for k, v in by_type.items())
            top_texts = "; ".join(f"{o['id']}: {o['text'][:90]}" for o in obs[:3])
            ins_part = (
                f" Linked to {len(related_ins)} active cluster(s): "
                + ", ".join(f"{i.id} [{i.status}, conf={i.confidence:.2f}]" for i in related_ins[:3])
                + "."
                if related_ins
                else ""
            )
            summary = (
                f"Entity [{eid}] ({ename}) has {detail['error_count']} segregated observation(s) "
                f"({type_desc}; peak severity {detail['max_severity']:.1f}). Key evidence [{', '.join(top_ids)}]: "
                f"{top_texts}.{ins_part}"
            )
            steps = [
                f"Inspect top signals [{', '.join(top_ids[:3])}] to isolate whether root cause is localized to [{eid}] or propagated via [{', '.join(reach[:3]) or 'direct links'}].",
                "Check control test & reconciliation status for any contradictory passing re-tests.",
                "Select disposition in Review Queue: 'Monitoring' if intermittent, 'Resolved' if remediated, or 'Not really faulty' if benign noise.",
            ]
            if any(i.status == "emerging" for i in related_ins):
                triage = "monitoring"
            elif any(i.status in {"ambiguous", "unknown_pattern"} for i in related_ins):
                triage = "monitoring"
            else:
                triage = "pending"

        if question:
            summary = f"Regarding '{question}' on [{eid}]: " + summary

        return {
            "title": f"AI Error Guidance — {ename} ({eid})",
            "summary": summary,
            "error_breakdown": [
                {"type": k, "count": v} for k, v in by_type.items()
            ],
            "guidance_steps": steps,
            "recommended_triage": triage,
            "citations": [eid] + top_ids + reach[:5],
            "citation_verified": True,
        }

    @staticmethod
    def _build_insight_guidance(ins: Insight, question: str | None) -> dict[str, Any]:
        ev_str = ", ".join(ins.evidence[:6])
        ent_str = ", ".join(ins.entities)
        steps: list[str] = []
        if ins.status == "emerging":
            steps.append(f"Corroborate linked evidence [{ev_str}] across affected entities [{ent_str}].")
            if ins.objectives_exposed:
                steps.append(f"Assess business impact on exposed objective(s): [{', '.join(ins.objectives_exposed)}].")
            steps.append("Place under active 'Monitoring' or 'Escalate' to engineering/operations owners.")
            triage = "monitoring"
        elif ins.status in {"ambiguous", "unknown_pattern"}:
            steps.extend(ins.open_questions or ["Validate incomplete or contradictory evidence with system owners."])
            steps.append("Manually classify after verification as 'Monitoring', 'Resolved', or 'Not really faulty'.")
            triage = "monitoring"
        else:
            steps.append(ins.why_not or "No material multi-signal correlation detected.")
            steps.append("Mark as 'Not really faulty' if confirmed benign noise.")
            triage = "not_faulty"

        summary = ins.narrative or f"[{ins.id}] ({ins.status}): {ins.risk} across [{ev_str}] on [{ent_str}]."
        if question:
            summary = f"Response for '{question}' on [{ins.id}]: " + summary

        return {
            "title": f"AI Guidance — {ins.risk} ({ins.id})",
            "summary": summary,
            "error_breakdown": [
                {"type": t.type, "record_id": t.record_id, "severity": t.severity, "day": t.day}
                for t in ins.timeline[:6]
            ],
            "guidance_steps": steps,
            "recommended_triage": triage,
            "citations": ins.evidence[:6] + ins.entities + ins.blast_radius[:4],
            "citation_verified": True,
        }

    @staticmethod
    def _explain_general(
        kg: KnowledgeGraph,
        insights: list[Insight],
        day: int,
        question: str | None,
    ) -> dict[str, Any]:
        priority = [i for i in insights if i.status in {"emerging", "ambiguous", "unknown_pattern"}]
        if question:
            q_lower = question.lower()
            for nid in kg.graph.nodes():
                if kg.graph.nodes[nid].get("node_type") != "record" and (
                    nid.lower() in q_lower or str(kg.graph.nodes[nid].get("name", "")).lower() in q_lower
                ):
                    detail = kg.get_entity_detail(nid, max_day=day)
                    if detail:
                        rel = [i for i in insights if nid in i.entities or nid in i.blast_radius]
                        return ErrorGuidanceBot._build_entity_guidance(detail, rel, question)

        if not priority:
            return {
                "title": f"Day {day} Overview — No Active Emerging Risks",
                "summary": f"Analyzed {len(kg.records_by_id)} records across {kg.graph.number_of_nodes()} graph nodes up to Day {day}; no adverse clusters crossed investigation thresholds.",
                "error_breakdown": [],
                "guidance_steps": ["Step forward in the replay clock or inspect suppressed noise patterns if needed."],
                "recommended_triage": "not_faulty",
                "citations": [],
                "citation_verified": True,
            }

        top = priority[0]
        return ErrorGuidanceBot._build_insight_guidance(top, question)

    def _optional_llm_guidance(
        self,
        fallback_summary: str,
        entity_detail: dict[str, Any] | None,
        insights: list[Insight],
        question: str | None,
        allowed_ids: set[str],
    ) -> str | None:
        cfg = self.assistant.effective()
        context = (
            f"Question: {question or 'Explain the errors and recommended investigation steps.'}\n"
            f"Allowed IDs: {sorted(allowed_ids)}\n"
            f"Context Summary: {fallback_summary}\n"
            f"Entity Detail: {entity_detail['errors_by_type'] if entity_detail else 'N/A'}\n"
            f"Insights: {[{'id': i.id, 'status': i.status, 'risk': i.risk, 'open_questions': i.open_questions} for i in insights[:3]]}\n"
            "Answer in 2-3 concise sentences and cite only IDs from Allowed IDs in every sentence."
        )
        return self.assistant.complete(
            [{"role": "user", "content": context}], system=str(cfg.get("system_prompt") or ""), cfg=cfg
        )

    # ---- multi-turn chat ----------------------------------------------------------------------
    def chat(
        self,
        kg: KnowledgeGraph,
        insights: list[Insight],
        day: int,
        messages: list[dict[str, str]],
        insight_id: str | None = None,
        entity_id: str | None = None,
    ) -> dict[str, Any]:
        """Grounded multi-turn chat. The deterministic guidance is always computed first: it is the
        answer when no model is configured and the fallback whenever the Citation Guard rejects a reply."""
        question = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "").strip()
        base = self.explain(kg, insights, day, entity_id=entity_id, insight_id=insight_id, question=question or None)
        result = {
            "answer": base["summary"],
            "guidance_steps": base.get("guidance_steps", []),
            "citations": base.get("citations", []),
            "mode": "deterministic",
            "citation_verified": base.get("citation_verified", True),
            "rejected_ids": [],
        }
        cfg = self.assistant.effective()
        if not question or not self.assistant.llm_available(cfg) or not kg.records_by_id:
            return result

        focus = [i for i in insights if i.id == insight_id] if insight_id else []
        ranked = focus or [i for i in insights if i.status != "none"][:5]
        allowed: set[str] = set(base.get("citations", []))
        lines: list[str] = []
        for ins in ranked:
            allowed.add(ins.id)
            allowed.update(ins.evidence[:40])
            allowed.update(ins.entities)
            allowed.update(ins.blast_radius[:10])
            lines.append(
                f"- {ins.id} [{ins.status}, confidence {ins.confidence:.2f}] {ins.risk}; entities {ins.entities[:6]}; "
                f"evidence {ins.evidence[:12]}; counter-evidence {ins.counter_evidence[:3]}; open questions {ins.open_questions[:3]}"
            )
            for t in ins.timeline[:8]:
                lines.append(f"    Day {t.day} {t.record_id} ({t.type}, sev {t.severity:.1f}): {t.summary[:140]}")
        if entity_id:
            allowed.add(entity_id)
        context = (
            f"Evidence context as known on Day {day} (no later information exists):\n"
            + ("\n".join(lines) if lines else "- No hypotheses above investigation thresholds.")
            + f"\nDeterministic analysis: {base['summary']}\nAllowed IDs: {sorted(allowed)}"
        )
        turns = max(0, int(cfg.get("history_turns", 6)))
        history = [
            {"role": m["role"], "content": str(m["content"])[:4000]}
            for m in messages[:-1][-turns * 2 :] if m.get("role") in {"user", "assistant"}
        ] if turns else []
        llm_msgs = [{"role": "user", "content": context}, {"role": "assistant", "content": "Understood. I will cite only Allowed IDs."}]
        llm_msgs += history + [{"role": "user", "content": question[:4000]}]
        reply = self.assistant.complete(llm_msgs, system=str(cfg.get("system_prompt") or ""), cfg=cfg)
        if not reply:
            result["llm_error"] = self.assistant.last_error
            return result

        checked = GroundedNarrator.verify_citations(
            reply, allowed, fallback=base["summary"], mode=str(cfg.get("citation_mode", "lenient"))
        )
        if self.audit:
            self.audit.log(
                event_type="CITATION_GUARD",
                day=day,
                payload={"context": "chat", "mode": checked.mode, "verified": checked.verified, "rejected_ids": checked.rejected_ids},
            )
        result.update(
            answer=checked.narrative,
            mode="llm" if checked.mode.startswith("verified") else "deterministic_fallback",
            citation_verified=checked.verified,
            rejected_ids=checked.rejected_ids,
            model=cfg.get("model"),
        )
        return result
