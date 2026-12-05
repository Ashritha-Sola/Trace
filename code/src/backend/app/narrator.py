"""Grounded explanation narrator with strict Citation Guard and optional LLM support."""

from __future__ import annotations

import re
from typing import Any

from .assistant import AssistantService
from .audit import AuditLogger
from .config import AppSettings
from .schemas import Insight


# Matches typical identifier tokens like INC-104, DEF-7, APP-PAY, CTL-12, KRI-22, REC-1
ID_TOKEN_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]{1,8}(?:[-_][A-Z0-9]{1,16})+\b")


class CitationGuardResult:
    def __init__(self, verified: bool, narrative: str, rejected_ids: list[str], mode: str) -> None:
        self.verified = verified
        self.narrative = narrative
        self.rejected_ids = rejected_ids
        self.mode = mode


class GroundedNarrator:
    """Produces explainable narratives strictly grounded in verified insight evidence IDs."""

    def __init__(
        self, settings: AppSettings, audit: AuditLogger | None = None, assistant: AssistantService | None = None
    ) -> None:
        self.settings = settings
        self.audit = audit
        self.assistant = assistant or AssistantService(settings)

    def narrate(self, insight: Insight) -> CitationGuardResult:
        """Generate narrative via optional LLM or deterministic template, then enforce Citation Guard."""
        allowed_ids = set(insight.evidence) | set(insight.entities) | set(insight.blast_radius)
        template_text = self._deterministic_template(insight)

        if self.assistant.llm_available():
            llm_text = self._call_optional_llm(insight)
            if llm_text:
                guarded = self.verify_citations(llm_text, allowed_ids, fallback=template_text)
                if self.audit:
                    self.audit.log(
                        event_type="CITATION_GUARD",
                        day=insight.day,
                        payload={
                            "insight_id": insight.id,
                            "mode": guarded.mode,
                            "verified": guarded.verified,
                            "rejected_ids": guarded.rejected_ids,
                        },
                    )
                return guarded

        guarded = self.verify_citations(template_text, allowed_ids, fallback=template_text)
        return guarded

    @staticmethod
    def verify_citations(text: str, allowed_ids: set[str], fallback: str, mode: str = "strict") -> CitationGuardResult:
        """Reject any sentence citing record/entity IDs outside the grounded evidence set.

        strict:  every sentence must cite at least one allowed ID, otherwise the whole text falls back.
        lenient: (chat) sentences citing an unknown ID are dropped, uncited connective sentences are kept,
                 and at least one sentence must carry a verified citation.
        """
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
        if not sentences:
            return CitationGuardResult(verified=True, narrative=fallback, rejected_ids=[], mode="template")

        rejected_ids: list[str] = []
        valid_sentences: list[str] = []

        cited_ok = 0
        for sent in sentences:
            cited = set(ID_TOKEN_PATTERN.findall(sent))
            unknown = sorted(cid for cid in cited if cid not in allowed_ids)
            if unknown:
                rejected_ids.extend(unknown)
            elif cited:
                valid_sentences.append(sent)
                cited_ok += 1
            elif mode == "lenient":
                valid_sentences.append(sent)
            else:
                # Sentence without any grounded citation is rejected under strict citation guard
                rejected_ids.append("<uncited_sentence>")

        if mode == "lenient":
            if cited_ok == 0:
                return CitationGuardResult(
                    verified=False,
                    narrative=fallback,
                    rejected_ids=sorted(set(rejected_ids)) or ["<no_verified_citation>"],
                    mode="template_fallback_after_guard",
                )
            return CitationGuardResult(
                verified=not rejected_ids,
                narrative=" ".join(valid_sentences),
                rejected_ids=sorted(set(rejected_ids)),
                mode="verified" if not rejected_ids else "verified_with_redactions",
            )

        if rejected_ids or not valid_sentences:
            return CitationGuardResult(
                verified=len(rejected_ids) == 0,
                narrative=fallback,
                rejected_ids=sorted(set(rejected_ids)),
                mode="template_fallback_after_guard" if rejected_ids else "template",
            )
        return CitationGuardResult(
            verified=True,
            narrative=" ".join(valid_sentences),
            rejected_ids=[],
            mode="verified",
        )

    @staticmethod
    def _deterministic_template(insight: Insight) -> str:
        ev_str = ", ".join(insight.evidence)
        ent_str = ", ".join(insight.entities) if insight.entities else "unassigned entities"
        bd = insight.confidence_breakdown

        if insight.status == "emerging":
            s1 = (
                f"Emerging risk '{insight.risk}' detected on Day {insight.day} with confidence "
                f"{insight.confidence:.2f} across evidence [{ev_str}] impacting [{ent_str}]."
            )
            s2 = (
                f"Accumulation across [{ev_str}] shows volume={bd.volume:.2f}, "
                f"diversity={bd.source_diversity:.2f}, persistence={bd.persistence:.2f}, "
                f"and severity_trend={bd.severity_trend:.2f}."
            )
            if insight.blast_radius:
                s3 = (
                    f"Neighbouring blast-radius entities [{', '.join(insight.blast_radius[:6])}] "
                    f"linked via [{ent_str}] warrant analyst review."
                )
                return f"{s1} {s2} {s3}"
            return f"{s1} {s2}"

        if insight.status == "ambiguous":
            q_hint = insight.open_questions[0] if insight.open_questions else "Evidence requires verification."
            return (
                f"Ambiguous signal cluster on [{ent_str}] (confidence {insight.confidence:.2f}) "
                f"spanning [{ev_str}] is flagged for human investigation: {q_hint}"
            )

        reason = insight.why_not or "Signals did not meet temporal and structural emergence thresholds."
        return f"No material emergence raised for [{ev_str}] ({ent_str}): {reason}"

    def _call_optional_llm(self, insight: Insight) -> str | None:
        cfg = self.assistant.effective()
        facts = (
            f"Status: {insight.status}\n"
            f"Risk: {insight.risk}\n"
            f"Day: {insight.day}\n"
            f"Confidence: {insight.confidence}\n"
            f"Allowed IDs: {sorted(set(insight.evidence) | set(insight.entities) | set(insight.blast_radius))}\n"
            f"Timeline: {[t.model_dump() for t in insight.timeline]}\n"
            f"Open Questions: {insight.open_questions}\n"
            f"Why Not: {insight.why_not}\n"
        )
        return self.assistant.complete(
            [{"role": "user", "content": facts}], system=str(cfg.get("narrator_prompt") or ""), cfg=cfg
        )
