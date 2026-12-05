# AI Models, Rules, Prompts, and Safeguards

## 1. Design Principle: Deterministic Detection, Grounded Narration
Risk detection, graph linking, and temporal scoring are **100% deterministic and reproducible**. Machine learning / NLP is used strictly for:
1. Semantic similarity scoring (`all-MiniLM-L6-v2` offline when available, or deterministic word + character n-gram TF-IDF cosine similarity fallback), and
2. Optional narrative phrasing when an LLM API key is explicitly provided.

The system **never** makes autonomous risk decisions. Every surfaced insight enters a human review queue (`pending` -> `accepted` / `dismissed` / `escalated`).

## 2. Deterministic Rules & Thresholds (`config/thresholds.yaml`)
- **Hybrid Linking Rule**: Two records receive a `HYBRID_LINK` only if they share at least one strong structural entity (`app`, `control`, `process`, `failure_mode`, `risk_theme`) AND pass `semantic_similarity_min` (`0.18`), OR share $\ge 2$ strong structural anchors.
- **Three-State Decision Gates**:
  - Concern gate (applied first): pass/mitigation records are counter-evidence, never corroboration. A pattern is assessed only if its *failing* evidence spans >= 2 days and has >= 3 records (or >= 2 records with average severity >= 3); otherwise it is `none` with a `why_not`.
  - `emerging`: `confidence >= 0.64`, `source_diversity >= 3`, `persistence >= 3 days`, `records >= 3`, and zero unresolved contradictions or high incompleteness/delay flags.
  - `ambiguous`: `confidence` in `[0.40, 0.64)`, OR raw score $\ge 0.40$ with contradictions (`CONTRADICTS` edge, or a passing test on the same control/application that follows earlier failing evidence and is not superseded by newer failures; a routine pass that predates the concern is shown as context only) or incomplete/delayed evidence. Generates specific `open_questions` for human analysts.
  - `none`: Below thresholds or textually similar records sharing zero structural anchors (`why_not` recorded).

## 3. Optional LLM Prompt & Strict Citation Guard (`narrator.py`)
When `OPENAI_API_KEY` / `LLM_API_KEY` is configured, the narrator prompts the LLM with only the cluster's verified timeline and allowed IDs (`evidence | entities | blast_radius`), instructing it to cite allowed IDs in every sentence.

**Citation Guard**:
1. Splits generated text into sentences and extracts all identifier tokens via regex.
2. Verifies every cited token belongs to `allowed_ids` and every sentence contains at least one grounded citation.
3. If any sentence cites an unknown/hallucinated ID or makes an uncited claim, the guard **rejects the LLM output**, logs a `CITATION_GUARD` event with `rejected_ids` to the tamper-evident audit log, and falls back to the verified deterministic template.

## 4. Tamper-Evident Audit Trail (`audit.py`)
Every record ingestion, graph diff, reasoning output, citation guard check, and reviewer decision is appended to `audit_log.jsonl` with `hash = SHA256(prev_hash + canonical_json(entry))`. Any post-hoc modification is immediately flagged by `GET /api/audit/verify`.

## Scope notes (what the numbers and guards do and do not claim)
- **"Confidence" is a weighted evidence score, not a calibrated probability.** It combines volume, source diversity, severity trend, persistence, graph connectedness and acceleration (weights in `config/thresholds.yaml`), minus penalties for contradictions, incompleteness and delay. Read it as "strength of evidence for this pattern", not as P(risk). The per-factor breakdown is shown with every assessment.
- **The Citation Guard checks provenance, not truth.** Every cited ID must exist in the evidence store and each sentence must cite at least one ID. It does not prove that the cited record supports the claim. Default narration is deterministic and template-based, so claims are built directly from those records.
- **Alternative explanations.** Change/release and business events on the same services in the window are listed as counter-evidence ("Alternative explanation: …"). They only appear once observed, and they inform the analyst without changing the score.
- **Failure-mode taxonomy** lives in `config/failure_modes.yaml`. Replace it for non-payments business units; no code change is needed.
- **Model downloads are off by default.** Transformer embeddings load from the local cache only, unless `RISK_RADAR_ALLOW_MODEL_DOWNLOAD=1` is set.
