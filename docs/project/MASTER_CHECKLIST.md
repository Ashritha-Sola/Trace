# Risk Radar (UC04 · T20) — Master Checklist & Engineering Audit

Audit date: 2026-12-06 (02:45–03:15 IST). Scope: the `Trace/` repository only (`codex/`, `wfhackathon/` and the outer template copy were excluded). The checklist is evidence-backed. Every status comes from code reading, a command run inside the Docker image (offline), a probe script, or a Playwright browser run against the running container. Probe scripts live outside the repo; their outputs are summarised in §1.

**Status legend:**
- `[x] VERIFIED`: complete and checked.
- `[ ] UNVERIFIED`: implemented but not verified.
- `[ ] PARTIAL`
- `[ ] MISSING`
- `[ ] FAILING`
- `[ ] BLOCKED`
- `N/A` (with reason)

**Priority:**
- **P0**: mandatory, critical or submission-blocking.
- **P1**: high-value and competitive.
- **P2**: stretch.

**Source:**
- **OFF**: official PDF, `Challenge_Overview.md` or the self-check script.
- **MEN**: mentor.
- **ENG**: engineering backlog.
- **DIF**: differentiator.

Owner is *unassigned* unless stated.

> ✅ **Implementation phase complete (2026-12-06 ~03:40 IST).** The status of every ISS item, with evidence, is in **§11 Fix log**. §1–§4 keep the original audit findings (the "before" state) for traceability.

> ⏰ **HARD FREEZE 06:00** (`artifacts/demo/DEMO.md`, `docs/README.md`). Items in §2 are the only ones that matter before the freeze.

---

## 1. Measured results (2026-12-06, inside `docker build` image, `--network=none`)

### 1a. Software tests (pass rates, NOT detection quality)
| Suite | Command | Result |
|---|---|---|
| Backend default | `docker run --rm --network=none IMAGE python -m pytest -q` | **30 passed, 1 deselected, 0 failed** (7.0 s) |
| 90K scale test (excluded by `pytest.ini` `-k "not 90k"`) | `… pytest -o addopts="" -k 90k` | **FAILED: 63.3 s vs 30 s budget** |
| Frontend unit | `cd code && node --test "test/frontend/*.test.mjs"` | **18 passed** (16 existing + 2 regression tests added by this audit) |
| Docker build (self-check step 1–2) | `docker build -f Dockerfile .` | **builds** |
| App answers HTTP (self-check step 4) | `docker run … --env-file .env.example` | `/` → 200, `/api/health` → 200 |
| Browser smoke (Playwright, 1440×900, main @ Day 47) | all 8 routes | All render with no page errors. One 404 from the Investigation deep link via `HYP-` id was **fixed** (ISS-23). No horizontal overflow at 1280 px. 0 unlabelled controls. |

### 1b. Detection evaluation (frozen thresholds, `python evaluate.py --versions data/datasets`)
| Version | Window | First emerging | False emerging | Off-target ambiguous/novel insight-days* | Final-day state |
|---|---|---|---|---|---|
| main | 39–63 | **47** | 0 | 103 | ambiguous |
| reseed | 39–63 | **47** | 0 | 73 | ambiguous |
| shifted | 53–77 | **55** | 0 | 78 | ambiguous |
| null | – | none | 0 | **113 (≥1 ambiguous/novel on 71 of 90 days)** | ambiguous |
| hard | 39–63 | **47** | 0 | 64 | ambiguous |

\* Measured by probe, not reported by `evaluate.py`. These are insight-days whose entities do not include the target or coupled service. They are false *ambiguous* alerts in the sense of Expected Outcome 2 and are currently unmeasured (ISS-06).

Notes:
- The A–E suite passes 5/5.
- The reason first-emerging is Day 47 in main, reseed **and** hard is ISS-05. It is not evidence strength.

### 1c. Performance (container on Windows/Docker Desktop, single process)
| Measure | Result |
|---|---|
| Challenge adapter (load + signal extraction, main) | 0.5 s (19,428 telemetry + 34,560 auth rows → 356 signal records) |
| Replay 90 days, engine only (main) | 2.0 s |
| `POST /api/datasets/select` + run_all with audit (main) | 4.3 s |
| Read endpoints (`/api/state`, `/api/day/47`, records, entity, history) | 5–55 ms; payloads 14–164 KB (`/api/day/47` 127 KB, history of 53 points 164 KB) |
| 90K synthetic replay (20 days) | 63.3 s. Profiled: **`get_blast_radius` ≈ 75 % of runtime** (77 M networkx neighbour lookups); `ingest_day` is second |
| Audit `log()` | Rereads the whole JSONL file on every write → O(n²) replay logging (`audit.py:_last_state`) |
| Generator reproducibility | `generate_datasets.py --out /tmp/regen`: **byte-identical** CSVs for all 5 versions (`_eval_only` differs only in CRLF/LF) |
| Data review (`review_data.py`) | 13 checks, **PASS** on all 5 versions (54,958–57,170 rows, 90-day span) |

---

## 2. Submission-critical before 06:00 (P0)
- [ ] **MISSING — SUB-01 Presentation deck** `docs/CodeItOn_LT_Demo_UC04_Team20_2026.pptx`: copy the template, fill every placeholder, delete the guidance slide (OFF `docs/README.md`).
- [ ] **MISSING — SUB-02 Demo video link** in `artifacts/demo/DEMO.md`: still `<PASTE-YOUR-LINK-HERE>`. Use unlisted YouTube or Loom, 2–3 min. Self-check warns on this.
- [x] **DONE — SUB-03** `docs/project/TEST_RESULTS.md` (§11). Original note: **PARTIAL — SUB-03 "Test results for the Expected Outcomes scenarios, incl. known limitations"** (OFF). Only the table in `DATA_DICTIONARY.md §3` exists. Publish §1b plus limitations ISS-04/05/06 honestly.
- [ ] **PARTIAL — SUB-04 Two-page summary** (`docs/project/EXECUTIVE_SUMMARY.md`): about one page, with stale claims (ISS-27).
- [x] **FIXED — SUB-05** thresholds now match the yaml; scope notes added. Original note: **PARTIAL — SUB-05 Description of AI models, prompts, rules, safeguards** (`AI_SAFEGUARDS.md`): thresholds in the doc (0.65/0.38/2/2) differ from `thresholds.yaml` (0.64/0.40/3/3).
- [ ] **UNVERIFIED — SUB-06 Repo root**: the evaluated repo must have `Trace/`'s contents at its root (Dockerfile, `code/`, `.github/`). The outer `codeiton26-uc04-t20/` working copy has an older Dockerfile, `backend/`, `data/` and `tests/`. Confirm which tree is pushed.
- [x] VERIFIED — SUB-07 Dockerfile at root builds; tests run offline in the image; app answers HTTP on the EXPOSEd port 8080.
- [x] VERIFIED — SUB-08 `.env.example` present; `.env` git-ignored; no secrets found in repo.
- [x] VERIFIED — SUB-09 Architecture diagram `artifacts/arch/architecture.svg` + `.png`.
- [x] VERIFIED — SUB-10 README is own text with setup instructions. Team roles are still "*role to be added*" (P1 cosmetic).
- [x] **FIXED — SUB-11** The 90K test runs in the default suite and passes (24.9 s vs a 30 s budget). Original note: **FAILING (excluded) — SUB-11** The 90K test is deselected in `pytest.ini`. That is honest, but the README must keep stating it as a known limitation until ISS-01 is fixed.

---

## 3. Official requirement traceability (UC04 PDF)
| ID | Requirement | Status | Evidence / gap |
|---|---|---|---|
| OUT-1 | True temporal emergence in window | [x] VERIFIED on own data | §1b 4/4 risk versions in window. Caveat: one risk family only (ISS-08); timing gated by ISS-05 |
| OUT-2 | No material emergence → no unsupported insight | [ ] PARTIAL | 0 false *emerging*. But ambiguous/novel insights are raised on 71/90 null days (ISS-06) and the final null state is "ambiguous" |
| OUT-3 | Ambiguous → present uncertainty, request human investigation | [x] VERIFIED (mechanism) | `temporal.py` status `ambiguous` + `open_questions` + `counter_evidence`; UI decision panel. Over-triggers (ISS-06) |
| OUT-4 | Novel pattern discovery (good-to-have) | [ ] PARTIAL | Louvain on ≤600 sampled records (`graph.py:detect_novel_communities`). Fires constantly as `unknown_pattern` (NOVEL-1/2 on most days). No seeded unseen family to prove novelty |
| REQ-5 | Ingest timestamped records over a configurable simulated timeline | [ ] PARTIAL | Replay step/seek/run-all works. **`observed_ts` is ignored for release**: records are released on event day (ISS-04) |
| REQ-6 | ≥3 artifact types | [x] VERIFIED | main: kri 260, ore 50, incident 26, control_failure 11, issue 9 |
| REQ-7 | KG connecting risks, failure modes, controls, apps, processes, org entities, evidence; continuously updated | [ ] PARTIAL | Incremental NetworkX graph with provenance ✓. **27 of 42 reference relationships dropped** (`monitors` 12, `mitigates` 6, `threatens` 5, `impacts` 4); 1 process node; 0 business-unit nodes; risk-theme nodes isolated (visible in graph screenshot) (ISS-07) |
| REQ-8 | Semantic matching + graph reasoning + temporal analysis | [x] VERIFIED (basic) | Hashing n-gram cosine gated by shared entities (`graph.py:ingest_day`); MiniLM optional and not in image |
| REQ-9 | Accumulation, persistence, increasing frequency/severity | [x] VERIFIED (basic) | `temporal.py:_score_cluster` volume/persistence/severity slope/acceleration over a fixed 7-day window |
| REQ-10 | Insight with risk/failure mode + affected entities | [x] VERIFIED | `Insight.risk`, `entities`, `blast_radius`, `objectives_exposed`. Labels come from a hardcoded payments taxonomy (ISS-12) |
| REQ-11 | Within defined detection window | [x] VERIFIED (A–E) | §1b |
| REQ-12 | Avoid insight for similar-but-unrelated signals | [ ] PARTIAL | Noise groups → status `none` with `why_not` ✓; ambiguous over-triggering (ISS-06) |
| REQ-13 | Explainable timeline + graph path | [x] VERIFIED | `timeline`, `graph_path_detailed`, Investigation tabs Evidence/Trajectory/Graph |
| REQ-14 | Audit trail: source records, graph changes, AI reasoning, reviewer actions | [ ] PARTIAL | Hash chain + verify ✓. **The log is deleted on every dataset load** (ISS-02); reviews are not persisted (ISS-03) |
| CON-1 | Synthetic data only | [x] VERIFIED | `review_data.py` PII check; generator fictional |
| CON-2 | No autonomous decisions | [x] VERIFIED | Reviews never alter scores (`test_review_traceability_no_future_leak_and_scores_unchanged`) |
| CON-3 | All AI reasoning explainable & auditable | [ ] PARTIAL | Deterministic score breakdown ✓; Citation Guard checks IDs only, not claims (ISS-19) |
| DATA-1 | 90 days, baseline Days 0–34, risk ≥ Day 35, develops ~3–4 weeks | [x] VERIFIED | Generator + `review_data.py` |
| DATA-2 | Row volumes per file, total 50–120K | [x] VERIFIED | 54,958–57,170 rows per version |
| DATA-3 | `event_ts` + `observed_ts` on every event record; ≥1 late feed; ≥1 gap | [x] VERIFIED in data / [ ] **not honoured by engine** (ISS-04) | customer_impact lag 2–4 d on 870/870 rows; 12 h telemetry gap |
| DATA-4 | Versions A main, B reseed, C shifted, D null, E hard; same schemas | [x] VERIFIED | E drops `security_fraud_alerts.csv` (permitted) |
| DATA-5 | Eval-only file per version, not used by detector | [x] VERIFIED | `_eval_only/` hidden by `datasets._hidden`; adapter never reads it; `test_ground_truth_does_not_influence_runtime_analysis` |
| DATA-6 | No answer-revealing labels in inputs | [x] VERIFIED for A–E / [ ] **FAILING for `card_payments_dataset.json`** (ISS-09) | grep found no EMERGING/ROOT_CAUSE/DECOY in CSVs |
| DATA-7 | Build/tune on A; run B–E without changing thresholds; report false alerts, timing error, final state | [x] VERIFIED (CLI) | `evaluate.py --versions`. **Not available in UI Evaluation Lab** for A–E (ISS-10) |
| DATA-8 | Single generator script, fixed seed + params (seed, risk_present, risk_start_day, risk_service, signal_strength, drop_domains, decoy_count) | [x] VERIFIED (presets) | `GeneratorConfig`; CLI exposes only `--out/--versions` (see FEAT-GEN) |

---

## 4. Issue register (root cause · files · evidence · fix · tests)
Backend and engine fixes need your authorization (per instructions). They have **not** been changed.

### Critical
- **ISS-01 [P0, FAILING] 90K scale test 63 s > 30 s.**
  - *Root cause:* `graph.py:get_blast_radius` BFS iterates `graph.neighbors()` of entity nodes that each have thousands of record neighbours, just to skip them; `queue.pop(0)`; called per cluster per day (396×).
  - *Evidence:* cProfile, 120 of 161 s.
  - *Fix:* maintain an entity-only adjacency (`dict[str, set]`) updated in `_ensure_edge` when both ends are non-record nodes; `deque`; cache per day.
  - *Second-order costs:* `ingest_day`'s full `records_by_id` scan for `window_recs` (use `records_by_day`).
  - *Tests:* re-enable the 90K test unchanged (keep the 30 s budget), plus a blast-radius equivalence test against the current implementation.
- **ISS-02 [P0] Audit trail deleted on every dataset load.**
  - *Root cause:* `replay.py:load_dataset` → `self.audit.reset()` (unlinks the file).
  - *Evidence:* 669 → 1 entries after a switch.
  - *Fix:* never delete; log `SEED_DATASET` with a dataset/run id into the same chain (or per-dataset chain files plus an index); UI filters by run.
  - *Tests:* switch dataset → chain length grows and verifies.
- **ISS-03 [P0] Human reviews lost on restart and on dataset switch.**
  - *Root cause:* `self.reviews` / `review_journal` are in memory only; `load_dataset` clears them; startup does not replay to the previous clock.
  - *Evidence:* probe restart → reviews 0, journal 0, current_day 0.
  - *Fix:* persist the review journal (JSONL in `RISK_RADAR_STATE_DIR`, keyed by dataset fingerprint), reload on start, and restore the clock.
  - *Tests:* restart test; review survives; fingerprint mismatch → not applied.
- **ISS-04 [P0] Event-time vs observed-time causality violated.**
  - *Root cause:* `challenge_adapter.py` assigns `day` from `event_ts` and only sets `delayed=True`; replay releases by `day`.
  - *Evidence:* 24 delayed records in main (e.g. `IMPBURST-SVC-CARD-GW-D54`) are visible 2–4 days before they were observable; customer_impact lag ≥1 day on all 870 rows.
  - *Fix:* release day = observed day (keep `event_day` for the timeline); compute burst aggregates per observed day; add a test that no record is visible before its `observed_ts`.
  - *Regressions:* detection days shift; re-run A–E.
- **ISS-05 [P0, detection quality] Emergence timing is set by a routine passing control test aging out of the 7-day window, not by evidence.**
  - *Root cause:* `temporal.py:_detect_contradictions` treats any `passed`/`resolved`/`mitigated` record in a cluster containing a sev≥3 record as a contradiction, and the emerging gate requires `not has_contradiction` (binary, regardless of the 0.017 penalty).
  - *Evidence:* main confidence is 0.845 on Day 41 (> 0.64) but stays ambiguous until CTLT-0009 (a scheduled pass on Day 40) leaves the window on Day 47. main, reseed and hard all detect on Day 47 despite different seeds and 0.68× signal.
  - *Fix:* contradiction only when the passing record targets the same control/entity *and* post-dates the failing evidence; gate on penalty magnitude, not presence.
  - *Tests:* routine passing test → no gate; targeted re-test → ambiguous.
- **ISS-06 [P0, detection quality] False ambiguous/novel alerts.**
  - *Evidence:* null raises ≥1 ambiguous/`unknown_pattern` insight on 71 of 90 days (113 insight-days); baseline days 5–34 of every version already carry ambiguous insights.
  - *Root cause:*
    - The ambiguous band starts at 0.40 with no corroboration gate.
    - `unknown_pattern` fires for Louvain communities with confidence ≥ 0.25.
    - `evaluate.py` does not count false ambiguous alerts, so it is invisible.
  - *Fix:* (1) add a false-ambiguous metric to `evaluate.py` (measurement only, safe); (2) after review, add baseline-relative gating or minimum corroborating sources for ambiguous/novel.
  - *Tests:* null ambiguous-days budget; per-version report.

### High
- **ISS-07 [P1] KG reference topology incomplete.**
  - `challenge_adapter.py` only maps `serves`, `depends_on` and `supports_objective`. It drops `monitors`, `mitigates`, `threatens` and `impacts` (27/42 edges).
  - There are no business-unit/process hierarchy nodes, and risks are isolated. This hurts the 20 % KG criterion.
  - *Fix:* map all relation types with `reference` provenance (control→service, control→risk, risk→objective); add process/BU nodes from services where available.
  - *Tests:* every `relationships.csv` row is present as an edge; blast radius includes risks.
- **ISS-08 [P1] Single risk family; no held-out generalisation.**
  - All A–E share one mechanism (card-gateway retry contention) and one topology; mentor asked for 6–8 datasets with 3–4 unseen.
  - Detector baselines are hardcoded to `day <= 33` (`challenge_adapter.py` ×4); unseen schemas need `services.csv` / `relationships.csv` / `service_telemetry.csv` / `incidents.csv` exact column names.
  - *Fix:* held-out family datasets (settlement, auth/OTP, vendor), baseline length from config / first N% of data, schema mapping for challenge files.
- **ISS-09 [P1] Scenario labels exposed at runtime for generic datasets.**
  - `ingestion.py` maps `scenario_id` / `scenario` / `case_id` columns into `Record.scenario_id`. That is stored on graph nodes, copied to `Insight.scenario_id`, and returned by `/api/state` and `/api/records`.
  - *Evidence:* `card_payments_dataset.json` exposes `SCEN-CARD-TRUE` / `SCEN-NOISE` / `SCEN-SETTLE-AMB` / `SCEN-TOK-NOVEL`.
  - `eval_harness._match_insight_to_gt` matches on `scenario_id` first, so its 4/4 is label-matched.
  - *Fix:* strip scenario columns at ingestion into an eval-only side map; match by evidence/entities only; label leakage test.
- **ISS-10 [P1] UI Evaluation Lab cannot evaluate the official A–E versions.**
  - `load_dataset_from_path` returns no ground truth for challenge folders, so `/api/eval` responds "Seed both records and ground truth".
  - *Fix:* `/api/eval` reads `_eval_only/<ver>_eval.json` for the active challenge dataset (eval path only) and reuses `evaluate_versions_suite` logic.
  - Also `eval_harness` false-alert counting ignores insights without `scenario_id`, i.e. all challenge data.
- **ISS-11 [P1] Concurrency: no engine lock.**
  - *Evidence:* 12 concurrent `POST /api/replay/step` → `current_day` 11 (a step lost). FastAPI sync endpoints run in a threadpool and mutate shared state.
  - *Fix:* a single `threading.RLock` around all mutating engine operations (step/seek/load/review/noise/bot seek).
  - *Tests:* concurrent-step test.
- **ISS-12 [P1] GET requests mutate the replay clock.**
  - `GET /api/day/{d}` for d > clock, and `/api/bot/explain` with a future day, call `seek_day` (`main.py:_current_day_payload`, `replay.bot_explain`).
  - *Evidence:* `GET /api/day/30` advanced the clock to 30. The frontend guards this (`store.loadDay` clamps), but the API contract is unsafe.
  - *Fix:* return 409 or the clamped day; only POST advances.
- **ISS-13 [P1] Invalid upload wipes the active dataset.**
  - *Evidence:* uploading `a.exe` returned 200 and reset to 0 records.
  - There is also no size limit (`await file.read()`), no extension allow-list, and no rejection of empty results.
  - *Fix:* reject unsupported types and empty parses before `load_dataset`; cap size (e.g. 25 MB, matching organiser guidance); stream to temp.
- **ISS-14 [P1] Audit write is O(n) per entry.**
  - `audit.py:_last_state` rereads the file on every `log()`; `/api/health` verifies the full chain on each call.
  - *Fix:* cache last seq/hash in memory (recover once at start).
- **ISS-15 [P1] Window off-by-one.**
  - Graph clusters use `min_link_day = day - 7` (8 days, `graph.py:ingest_day`), but scoring uses `day - 6` (7 days, `replay.py:step_day`). Precomputed clusters include records outside the scoring window.
  - There is also no lifecycle-aware retention: open issues and failed controls drop out after 7 days.

### Medium
- **ISS-16 [P2] Security baseline.**
  - CORS `*` with all methods.
  - No authentication or RBAC; reviewer identity is free text with no length limits (3,000-char rationale accepted).
  - No rate limiting.
  - No threat model doc.
  - Path traversal is correctly rejected ✓.
- **ISS-17 [P2] Pre-Day-0 context dropped.**
  - Issues opened 3–12 months earlier and 2–4 quarters of control-test history are filtered out (`day >= 1`).
  - `changes_releases.csv` (incl. the causal `CHG-0042`) and `business_events.csv` (the promo decoy's legitimate explanation) are **never ingested**. That rules out "alternative explanation: business event" reasoning.
- **ISS-18 [P2] Score semantics.**
  - The UI and API call the weighted heuristic "confidence"; it is not a calibrated probability.
  - Emergence strength, evidence sufficiency, impact and review priority are conflated in one number (mentor/ENG §11).
- **ISS-19 [P2] Citation Guard checks only that IDs exist and each sentence cites one.** It does not check claim support. This is fine offline because narration is deterministic, but doc wording should not overclaim.
- **ISS-20 [P2] `infer_failure_mode` uses a hardcoded payments taxonomy in code** (`semantics.DEFAULT_FAILURE_MODES`). Non-payment datasets get misleading labels; move it to config.
- **ISS-21 [P2] Temporal page makes 47 requests** (one `/api/day/{d}` per processed day, bounded pool). Add a compact lifespan/summary endpoint.
- **ISS-22 [P2] Large per-day payloads (110–127 KB)** return the full `timeline` and `abstract_map` on every day request; history points repeat full evidence lists (164 KB). Paginate or slim them.

### Low
- **ISS-23 [FIXED in this audit] Investigation deep link with a hypothesis id (`#/investigate/HYP-…`) returned "Assessment not found"** (404 on `/api/insights/HYP-…`), even though the IA documents `#/investigate/{hypothesis_id}` and the page shows the HYP id as the shareable identity. See §9.
- **ISS-24 [FIXED in this audit] Unescaped API text in the audit filter** (`assurance.js` built `<option>` from `event_type` with a raw template string). This contradicted the README claim "UI escapes all API-provided text". See §9.
- **ISS-25 [P2]** Cytoscape console warning "custom wheel sensitivity" on the graph page (cosmetic).
- **ISS-26 [P2]** `semantics._try_load_sentence_transformer` falls back to an online download if the model is not cached (only when `requirements-ml.txt` is installed). In an offline image this can stall startup; use `local_files_only` only.
- **ISS-27 [P1 docs] Stale or inconsistent docs:**
  - `AI_SAFEGUARDS.md` thresholds and gates.
  - `EXECUTIVE_SUMMARY.md` mentions Python 3.14 and `evaluate.py --tune` (tuning needs GT in seeded-store format; not usable on A–E).
  - `README` says "Datasets (challenge CSV folders…)", which is fine, but the team roles are placeholders.
- **ISS-28 [P2]** `inject_demo_noise` records carry `scenario_id="LIVE-NOISE"` (label in runtime data) and ids `NOISE-{len+1}` that can collide after repeated injections.

---

## 5. Module verification (one by one)
| Module | Verified behaviour | Status |
|---|---|---|
| `generate_datasets.py` | A–E presets, seeded, byte-reproducible, eval-only files | [x] VERIFIED |
| `review_data.py` | 13 checks of the official review prompt | [x] VERIFIED (all PASS) |
| `challenge_adapter.py` | Diurnal-baseline z-score KRIs, bursts, discrete events | [ ] PARTIAL (ISS-04, 07, 08, 17) |
| `ingestion.py` / `pyseed.py` | CSV/JSON/JSONL/ZIP/TXT, alias mapping (`column_mapping.yaml`) | [x] VERIFIED by tests / [ ] ISS-09, ISS-13 |
| `datasets.py` | Dynamic discovery, `_`-hidden eval dirs, traversal-safe select | [x] VERIFIED (test + probe) |
| `graph.py` | Typed nodes, provenance, as-of-day views, blast radius, Louvain | [x] VERIFIED (provenance/history tests) / [ ] ISS-01, 07, 15 |
| `semantics.py` | Hashing n-gram embeddings, cache, TF-IDF noise pairs | [x] VERIFIED (offline) / ISS-20, 26 |
| `temporal.py` | Weighted features, penalties, 3+1 states, why_not, projections | [x] VERIFIED / [ ] ISS-05, 06, 18 |
| `replay.py` | Clock, identity lineage, two-clock reviews, history | [x] VERIFIED (history/identity tests) / [ ] ISS-02, 03, 11, 12 |
| `narrator.py` / `bot.py` | Deterministic narration offline; optional LLM with 12 s timeout + guard | [x] VERIFIED offline / [ ] UNVERIFIED with LLM |
| `audit.py` | SHA-256 chain, tamper detection | [x] VERIFIED (test) / [ ] ISS-02, 14 |
| `eval_harness.py` / `evaluate.py` | Window scoring; A–E suite | [x] CLI VERIFIED / [ ] ISS-06, 09, 10 |
| `main.py` API | 24 `/api` routes + static UI; error codes for bad day/dataset | [x] VERIFIED latency / [ ] ISS-11, 12, 13, 16 |
| Frontend (vanilla ES modules + Cytoscape) | 8 workspaces, global day clock, read-only history | [x] VERIFIED in browser (§7) |
| Docker / self-check | build, offline tests, HTTP | [x] VERIFIED |

Known items from the previous worklog, re-verified:
- 90K test → **still failing** (ISS-01, root cause now measured).
- Scenario labels → **confirmed** for generic datasets (ISS-09).
- Ground-truth isolation → verified for challenge folders.
- Audit cleared on switch → **confirmed** (ISS-02).
- Reviews lost on restart → **confirmed** (ISS-03).
- Novel/noise identity → mitigated by evidence-overlap linking in `_assign_identity` and tested (`test_positional_ids_recurrence…`); ids remain positional (P2).
- Limited KG hierarchy → **confirmed** (ISS-07).
- Large history responses → 164 KB (ISS-22).
- Docker offline tests → **verified passing**.

---

## 6. Product backlog (mentor + engineering), atomic and testable
`[ ]` unless verified. Dependencies are in brackets.

**Data & generalisation**
- [ ] P1 DATA-G1 3–4 held-out datasets with **different risk families** (settlement backlog, OTP/auth degradation, vendor SLA) frozen before tuning. [FEAT-GEN]
- [ ] P1 DATA-G2 Baseline window derived from data or config, not `day <= 33`. [ISS-08]
- [ ] P1 DATA-G3 Challenge-file schema mapping and a compatibility report (recognised files, mapped columns, missing fields, degraded capabilities).
- [ ] P2 DATA-G4 Robustness fixtures: empty/malformed CSV, duplicate keys, mixed TZ, unknown severities, extra/missing columns (catalogue items 76–95).
- [ ] P2 DATA-G5 Ingest changes/releases and business events as context and alternative explanations. [ISS-17]

**Temporal & detection**
- [ ] P0 TMP-1 Observed-time release. [ISS-04]
- [ ] P0 TMP-2 Targeted contradiction logic. [ISS-05]
- [ ] P0 TMP-3 False-ambiguous metric in the evaluator, then gating. [ISS-06]
- [ ] P1 TMP-4 Lifecycle-aware retention for open issues and failed controls beyond 7 days. [ISS-15]
- [ ] P1 TMP-5 Baselines and ablations: single-threshold, count, temporal-only, graph-only vs full model (same protocol). Proves "single threshold cannot detect".
- [ ] P2 TMP-6 Separate score dimensions: emergence, sufficiency, impact, review priority. [ISS-18]

**Knowledge graph**
- [ ] P1 KG-1 All reference relations. [ISS-07]
- [ ] P1 KG-2 Process/BU hierarchy for semantic-zoom Level 0–1.
- [ ] P2 KG-3 Edge validity intervals and graph diff UI between days.

**Platform**
- [ ] P0 PLT-1 Engine lock. [ISS-11]
- [ ] P0 PLT-2 Persistent audit across datasets. [ISS-02]
- [ ] P0 PLT-3 Persistent reviews and state recovery. [ISS-03]
- [ ] P1 PLT-4 Side-effect-free GETs. [ISS-12]
- [ ] P1 PLT-5 Upload hardening. [ISS-13]
- [ ] P1 PLT-6 O(1) audit append. [ISS-14]
- [ ] P1 PLT-7 Blast-radius index → 90K < 30 s. [ISS-01]
- [ ] P2 PLT-8 Live updates via SSE (currently request/response replay only).
- [ ] P2 PLT-9 RBAC reviewer roles, CORS allow-list, input limits, threat model doc. [ISS-16]

**Evaluation**
- [ ] P1 EVAL-1 UI Evaluation Lab runs the A–E suite. [ISS-10]
- [ ] P1 EVAL-2 Label-free matching; strip scenario ids. [ISS-09]
- [ ] P2 EVAL-3 Evidence precision/recall at detection time, hypothesis stability, replay determinism test.

**Testing gaps** (none of these exist today)
- [ ] P1 Tests that run the **real A–E datasets** in pytest (currently only the CLI).
- [ ] P1 Concurrency test.
- [ ] P1 Restart/persistence test.
- [ ] P1 Observed-time leakage test.
- [ ] P1 Upload validation test.
- [ ] P2 Playwright E2E checked into `code/test` (this audit's scripts are outside the repo).
- [ ] P2 axe accessibility run.
- [ ] P2 Property/metamorphic test: reseed → same outcome.

---

## 7. UI/UX verification (no redesign; browser evidence)
- [x] VERIFIED Navigation: 8 workspaces grouped Monitor / Analyse / Evidence / Assurance; global day stepper; "As of Day N" read-only historical view; retrospective-decision warning.
- [x] VERIFIED Real backend data on every page (no mock data found); loading/empty/error states present (`emptyState`, `errorState`, skeletons).
- [x] VERIFIED Investigation: score breakdown with weights × signal = contribution, thresholds marked, narrative with verified citations, decision panel (6 decisions + rationale + reviewer).
- [x] VERIFIED Graph: layered Controls → Systems → Processes/Failure modes → Objectives; Landscape/Entities/Evidence levels; focus by hypothesis; search; legend; provenance styles.
- [ ] PARTIAL Graph content: risk-theme nodes disconnected; no BU/process hierarchy (backend ISS-07).
- [x] VERIFIED Accessibility smoke: 0 unlabelled controls; keyboard focus reaches nav; contrast unit tests; no overflow at 1280×720. An axe/screen-reader audit was not performed.
- [ ] PARTIAL "Real-time": replay is request/response (Step / Run to Day N); no push updates (PLT-8).
- [x] VERIFIED No future-review leakage in historical views (`review_as_of`, tests in `test_review_identity.py`).

---

## 8. Differentiator backlog (after P0s)
| ID | Feature | Analyst/judging value | Depends on | Effort | Proof |
|---|---|---|---|---|---|
| **FEAT-GEN** | **Dynamic dataset generation from the Data Explorer ("Generate dataset")** | Judges can create unseen variants live; proves no overfitting | Generator refactor | M | See spec below |
| DIF-1 | Why-today-vs-yesterday diff (evidence added/dropped, gate that flipped) | Temporal 20 % + explainability 15 % | history API (exists: `evidence_added/dropped`) | S | UI shows the gate change on Day 47 |
| DIF-2 | Evidence sensitivity (exclude record/source → recompute in isolated engine) | Challenge the AI | ISS-11 lock | M | Test: original history unchanged |
| DIF-3 | Alternative explanations from business events and changes | Noise/ambiguity 10 % | ISS-17 | M | Promo decoy explained in `why_not` |
| DIF-4 | Business-objective impact path (control→risk→objective) | KG 20 % | ISS-07 | S | Path rendered from reference edges |
| DIF-5 | Recovery/recurrence tracking (episodes exist in history API) | Temporal | – | S | Day 50 relapse shown as episode |
| DIF-6 | Offline AI resilience panel (semantic backend, LLM availability) | Mentor "what if Claude is down" | – | S | `/api/health` already exposes `semantic_backend` |
| DIF-7 | Grounded assistant with claim-support check | Explainability | ISS-19 | M | Unsupported claim rejected in test |

**FEAT-GEN specification (not implemented; awaiting authorization):**
- *Reuse:* `generate_datasets.py: GeneratorConfig` and `generate_version(cfg, out_root)`. No parallel generator.
- *API:* `POST /api/datasets/generate {name, seed, risk_present, risk_start_day, risk_service, signal_strength, drop_domains[], decoy_count}`.
- *Validation:* Pydantic bounds; `risk_service` ∈ services; name slug-only; job lock; one job at a time.
- *Output:*
  - Data goes to `data/generated/<slug>/`, auto-discovered by `datasets.discover_datasets`.
  - The eval file goes to `data/generated/_eval_only/<slug>_eval.json`, which `_describe` already recognises and which stays hidden from runtime.
  - Write a manifest (seed, params, generator version, row counts, sha256) and run `review_data` checks on the result.
- *UI:* button and form in the Data Explorer → Datasets tab (existing layout), with progress, success and error states; refresh the dataset list.
- *Gaps to close:*
  - Duration is fixed at 90 days (`range(90)`).
  - Only one risk mechanism exists. Changing the seed varies noise but not the story, so meaningful variation needs ≥2 additional scenario families (ties to DATA-G1).
  - Size is not configurable.
- *Tests:*
  - Same seed → identical bytes; different seed → different rows, same schemas.
  - The eval file is never returned by `/api/datasets`.
  - Invalid parameters → 422.
  - Concurrent generate → 409.

---

## 9. Changes made during this audit (UI-only, as authorised)
| File | Change | Verification |
|---|---|---|
| `code/src/frontend/js/pages/common.js` | Added pure `resolveInsight(insights, id, hyp)`: accepts assessment ids and HYP lineage ids | Node test; Playwright: `#/investigate/HYP-D38-CLU-SVC-CARD-GW?day=47` now renders the assessment |
| `code/src/frontend/js/pages/investigate.js` | Uses `resolveInsight` (behaviour for INS ids unchanged) | Playwright INS link unchanged |
| `code/src/frontend/js/pages/assurance.js` | Event-type `<option>`s built with the escaping `html` template | Node test with a hostile value; Playwright: filter options render |
| `code/test/frontend/ui.test.mjs` | 2 regression tests | 18/18 pass |
| `docs/project/MASTER_CHECKLIST.md`, `docs/project/AUDIT_HANDOFF.md` | New | – |

No backend, dataset, config, threshold or test-budget changes were made.

---

## 10. Recommended order (dependencies × severity × scoring)
1. **Before 06:00 (no code risk):** SUB-01 deck, SUB-02 demo link, SUB-03 test-results doc (use §1b with honest limitations), SUB-05/ISS-27 doc fixes, SUB-06 confirm repo root.
2. ISS-11 engine lock → ISS-02 persistent audit → ISS-03 persistent reviews (small, contained, protect the demo).
3. ISS-01 blast-radius index (re-enables the 90K test without relaxing the budget).
4. ISS-06 step 1 (false-ambiguous metric in `evaluate.py`; measurement only).
5. ISS-04 observed-time release + ISS-05 targeted contradictions (detection-affecting: re-run A–E after each and record results).
6. ISS-07 full reference topology (KG 20 %), ISS-10/ISS-09 evaluation integrity.
7. ISS-12/13/14 API hardening, then FEAT-GEN and DATA-G1 held-out families.


---

## 11. Fix log (implementation phase, 2026-12-06)

Verification environment: the `trace-audit` Docker image run offline (`--network=none`) with the live code mounted.
- Final pytest run: **49 passed**, including the 90K test.
- Node UI tests: **18/18**.
- Organiser `self-check.sh`: all ✅ except the demo link (⚠️, team action).
- Playwright smoke of all 8 routes: 0 API errors, 0 page errors.
- Regression tests for this phase are in `code/test/test_audit_regressions.py` (19 tests).

| ID | Status | Root cause verified → fix | Evidence / regression test |
|---|---|---|---|
| ISS-01 | ✅ FIXED | BFS walked record neighbours → entity adjacency index `_entity_adj` (also used by entity detail and the abstract map) | 90K: 63.3 s → 24.9 s, budget unchanged at 30 s; `-k "not 90k"` removed from `pytest.ini` |
| ISS-02 | ✅ FIXED | `load_dataset` called `audit.reset()` → the audit log is append-only across datasets, and the seed entry carries `dataset_key` | `test_audit_trail_survives_dataset_switch`; live chain verify: 1174 entries intact |
| ISS-03 | ✅ FIXED | Reviews were held only in memory → atomic `engine_state.json` per dataset key stores reviews, journal and clock, restored at start-up; other datasets never inherit them; eval engines never restore | `test_reviews_and_clock_persist_across_restart` |
| ISS-04 | ✅ FIXED | `observed_ts` was ignored → every record is released on its observed day (`delayed` set, event/observed day kept in `extra`) | `test_records_are_released_on_observed_day_and_baseline_is_causal` |
| ISS-05 | ✅ FIXED | Any pass counted as a contradiction → a pass contradicts only after prior failing evidence on the same control/app and when not superseded; otherwise it is a context note | `test_routine_pass_does_not_contradict_but_targeted_retest_does`; A/B/E detection Day 47 → **41** (window 39–63) |
| ISS-06 | ✅ FIXED | Pass records counted as corroboration, plus no concern gate → features use failing evidence only; concern gate (≥2 failing days and ≥3 records, or ≥2 records with average severity ≥3); novel upgrade only from a non-none status; off-target metric added to `evaluate.py` | Off-target ambiguous insight-days: main 103→9, reseed 73→0, shifted 78→12, hard 64→6; null days 71→4. Test `test_official_versions_pass_with_bounded_false_ambiguity` (≤15) |
| ISS-07 | ✅ FIXED | Only serves, depends_on and supports were modelled → all `relationships.csv` relations become reference edges (MONITORS, MITIGATES, THREATENS, IMPACTS…); missing sources are added | 0/42 rows missing, 0 isolated nodes; `test_every_catalogue_relationship_is_a_graph_edge` |
| ISS-08 | ◐ PARTIAL | Baseline is now causal (warm-up `min(33, span/2)` days from config; statistical KRIs only after it) | Generalisation to further risk families needs FEAT-GEN (optional, awaiting approval) |
| ISS-09 | ✅ FIXED | `scenario_id` flowed from ingestion into records, graph nodes and insights, and eval matched on it → stripped at ingestion; eval matching is label-free (evidence/entities); every unmatched emerging insight counts as a false alert | `test_scenario_labels_never_reach_runtime_outputs` |
| ISS-10 | ✅ FIXED | `/api/eval` needed seeded GT → challenge folders are scored from `_eval_only/<ver>_eval.json` by the same function as `evaluate.py --versions`; snapshot under lock, replay outside it | `test_eval_endpoint_scores_challenge_folder_from_eval_only_labels`; UI Evaluation Lab shows 100% on main |
| ISS-11 | ✅ FIXED | No engine lock → `ENGINE_LOCK` (RLock) on all `/api` routes | `test_concurrent_steps_are_serialised` (12 threads → Day 6, chain valid) |
| ISS-12 | ✅ FIXED | GET seeked the clock forward → 409 for a day beyond the clock; `bot_explain` never seeks forward | `test_reading_a_future_day_does_not_move_the_clock` |
| ISS-13 | ✅ FIXED | Upload replaced the dataset before validating → 415 on suffix, 413 on size (`MAX_UPLOAD_BYTES`), 422 on parse or empty input; the active dataset is untouched | `test_invalid_uploads_leave_active_dataset_untouched`; live `a.exe` → 415 |
| ISS-14 | ✅ FIXED | O(n) re-read on each append → in-memory tail cache | covered by the audit tests |
| ISS-15 | ◐ PARTIAL | Off-by-one fixed (graph link window = scoring window) | Lifecycle-aware retention for open issues is not implemented (limitation) |
| ISS-16 | ◐ PARTIAL | CORS is opt-in (`CORS_ALLOW_ORIGINS`), GET/POST only; input length limits on reviewer, rationale and question | `test_api_input_limits`. Auth/RBAC, rate limiting and a threat model are out of prototype scope (limitation) |
| ISS-17 | ◐ PARTIAL | `changes_releases.csv` and `business_events.csv` are ingested as service context events, released on the observed day, shown as "Alternative explanation" counter-evidence (no score effect) | `test_change_and_business_events_surface_as_causal_alternative_explanations` (e.g. CHG-0042 pool tuning, Day 34). Pre-Day-0 issue and control-test history is still not ingested |
| ISS-18 | ✅ DOCS | "Confidence" is documented as a weighted evidence score, not a probability | `AI_SAFEGUARDS.md` scope notes |
| ISS-19 | ✅ DOCS | The Citation Guard scope (provenance, not truth) is stated | `AI_SAFEGUARDS.md` scope notes |
| ISS-20 | ✅ FIXED | Taxonomy moved to `config/failure_modes.yaml` (the code default is only a fallback) | `test_failure_mode_taxonomy_is_configurable` |
| ISS-21 | ⏸ DEFERRED | Temporal page makes 47 requests (works; the page loaded in 0.7 s in the smoke test) | Optional perf item |
| ISS-22 | ⏸ DEFERRED | Large day payloads | Optional perf item |
| ISS-23 | ✅ FIXED (audit) | — | ui.test.mjs |
| ISS-24 | ✅ FIXED (audit) | — | ui.test.mjs |
| ISS-25 | ⏸ WON'T FIX | The Cytoscape wheel-sensitivity warning is cosmetic; changing it alters the approved zoom feel | — |
| ISS-26 | ✅ FIXED | The model loads from the local cache only; a download needs `RISK_RADAR_ALLOW_MODEL_DOWNLOAD=1` | code review |
| ISS-27 | ✅ FIXED | `AI_SAFEGUARDS` thresholds, `EXECUTIVE_SUMMARY` Python/tuning claims, and the README 90K and limitations text are corrected | — |
| ISS-28 | ✅ FIXED | Noise IDs are collision-free (`NOISE-{uid}`); the `LIVE-NOISE` label is removed | covered by the label-leak test |

**A–E official evaluation, frozen thresholds** (`python evaluate.py --versions data/datasets`):

| Version | Window | Detected (before → after) | False emerging | Off-target ambiguous insight-days (before → after) | Result |
|---|---|---|---|---|---|
| main | 39–63 | 47 → **41** | 0 | 103 → 9 | PASS |
| reseed | 39–63 | 47 → **41** | 0 | 73 → 0 | PASS |
| shifted | 53–77 | 55 → **55** | 0 | 78 → 12 | PASS |
| null | — | — | 0 | 71 days → 4 days | PASS |
| hard | 39–63 | 47 → **41** | 0 | 64 → 6 | PASS |

**Remaining limitations:**
- One risk family (ISS-08).
- Null shows 4 ambiguous insight-days, all single-domain security bursts on SVC-TOK-VLT.
- No auth/RBAC or rate limiting.
- No lifecycle retention.
- Pre-Day-0 history is not ingested.
- ISS-21/22 payload sizes.

**Optional features still awaiting approval:**
- FEAT-GEN dynamic dataset generation.
- Extra scenario families.
- Evidence sensitivity analysis.
- SSE.
- Extra AI capabilities.
