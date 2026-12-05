# AI Models, Rules, Prompts, and Safeguards

## 1. Design principle: deterministic detection, grounded language
Signal extraction, graph linking and temporal scoring are **deterministic and reproducible**. Machine learning / NLP is used only for:
1. Semantic similarity (offline word + character n-gram hashing vectors by default; `all-MiniLM-L6-v2` sentence embeddings when `code/requirements-ml.txt` is installed).
2. Optional phrasing of narratives and chat answers by an OpenAI-compatible LLM. It is never used to detect, score or classify.

Trace **never** makes autonomous risk decisions. Every hypothesis waits for a human decision (monitoring, accepted, escalated, resolved, not faulty, dismissed); decisions are audited and never change scores or thresholds.

## 2. No tuning constants in code
Every number that shapes detection lives in YAML under `code/src/config/`:

| File | What it controls |
|---|---|
| `signal_extraction.yaml` | How raw feeds become evidence: baseline window (learned from the uploaded data, shrinks for short timelines), z-score weights and cutoffs, burst multipliers, delay definitions, severities |
| `thresholds.yaml` | Scoring weights, decision thresholds, penalties, novelty settings, score-shaping constants (`scoring:`) and graph construction constants (`graph:`) |
| `failure_modes.yaml` | Failure-mode taxonomy used to name clusters; risk themes in an uploaded `risks.csv` are added automatically |
| `column_mapping.yaml` | Column-name aliases, type and severity vocabularies for flat uploads |
| `assistant.yaml` | AI assistant defaults (endpoint, model, temperature, prompts, Citation Guard mode) |

Thresholds are tuned on dataset version A (`main`) and frozen for versions B–E.

## 3. Decision rules (`thresholds.yaml`, shipped values)
- **Hybrid link**: two records link only if they share at least one strong entity (application, control, process, failure mode, risk theme) **and** semantic similarity ≥ `semantic_similarity_min` (0.18), or they share ≥ `strong_link_min_shared` (2) strong entities.
- **Emerging**: confidence ≥ `emerging_threshold` (0.64), ≥ 3 artifact types, ≥ 3 active days, ≥ 3 records, mean severity ≥ 2.6, no unresolved contradiction, and no missing-data gate (incompleteness > 25 % or > 33 % delayed signals).
- **Ambiguous**: confidence in [`ambiguous_threshold` (0.40), 0.64), or raw score ≥ 0.40 with contradictions, incomplete or delayed evidence. Produces specific open questions for the analyst.
- **Unknown pattern**: linked, severe or taxonomy-unmatched clusters outside the rules, routed to a human (also Louvain communities outside known clusters).
- **Not raised**: below thresholds, or textually similar records with no shared structural anchor (`why_not` recorded).

## 4. LLM use and the Citation Guard
The model only ever sees the evidence known on the viewed day: hypothesis status, confidence, entities, evidence ids, timeline, counter-evidence and an explicit list of **Allowed IDs**. Prompts (`system_prompt`, `narrator_prompt`) are editable by administrators in **Settings → Assistant** and audited (`ASSISTANT_CONFIG_UPDATE`, fields only).

**Citation Guard** (`narrator.py`), applied to every model output:
1. Split the text into sentences and extract identifier tokens.
2. Any sentence citing an id outside Allowed IDs is removed; the removed ids are reported to the analyst (`rejected_ids`) and logged as a `CITATION_GUARD` audit event.
3. `strict` mode (narration): every sentence must cite an allowed id, otherwise the whole output is replaced by the deterministic template.
   `lenient` mode (chat default): connective sentences without ids are kept, but at least one sentence must carry a verified citation, otherwise the deterministic answer is shown.

Without a configured model (or when it errors or times out), Trace answers deterministically from the evidence store, so the analyst flow never depends on an external service.

## 5. Secrets and access
- The LLM API key is read from the environment only (`LLM_API_KEY` / `OPENAI_API_KEY`); it is never stored in the database, never returned by the API, and cannot be set through the UI.
- Authentication: PBKDF2-SHA256 password hashes with per-user salts, random session tokens stored only as SHA-256 hashes, HttpOnly SameSite=Strict cookie. Roles: `admin` (assistant configuration, user creation) and `analyst`.
- The signed-in user is the reviewer of record; a client cannot submit a decision under another name.

## 6. Tamper-evident audit trail (`audit.py`)
Record ingestion, graph diffs, reasoning outputs, Citation Guard checks, chat questions (mode and citations), dataset uploads, sign-ins and reviewer decisions are appended to `audit_log.jsonl` with `hash = SHA256(prev_hash + canonical_json(entry))`. Any later modification is flagged by `GET /api/audit/verify`.
