# Trace (UC04 · T20): Master Checklist (regenerated 2026-12-06, ~05:15 IST)

**Scope:** the `Trace/` repository after the teammate merge (`87ee135`, `73b8513`) and the work in this session.

**Evidence:** measured in the Docker image, offline. Details are in `TEST_RESULTS.md`.

**Legend:** `[x]` verified · `[~]` partial · `[ ]` missing.

## Submission (organiser README, section 5)
- [x] **README** is the team's own, with problem, solution, architecture, how to run, tech stack and security.
  - [ ] Team roles still need filling in (team action).
- [x] **Code and tests:** source under `code/src`, tests under `code/test`. 72 pytest tests pass with no internet.
- [x] **Dockerfile** builds from a fresh clone, includes pytest, listens on 0.0.0.0:8080. `docker-compose.yml` is present.
- [x] **Architecture diagram:** `artifacts/arch/`.
- [ ] **Demo video link** in `artifacts/demo/DEMO.md` (team action; skipped by request).
- [ ] **Presentation deck** (team action; skipped by request).
- [x] **`.env.example`** lists the variables with no real values.
- [x] **`submission.yaml`** and **`Data and FAQs/`** are untouched.
- [x] **Organiser self-check:** all ✅ except the demo link.

## Official requirements (UC04)
- [x] **Ingest timestamped records over a simulated timeline.** Records are released on their observed day; day-by-day replay.
- [x] **At least 3 artifact types.** KRIs, ORE, incidents, control tests, issues and telemetry-derived signals.
- [x] **Knowledge graph of risks, controls, apps, processes, objectives and evidence, updated each day.** All 42 relationship rows become edges.
- [x] **Semantic matching, graph reasoning and temporal analysis combined.**
- [x] **Insight with risk, affected entities and evidence, inside the detection window.** 6/6 risk datasets pass.
- [x] **No insight for similar-but-unrelated signals.** 0 false emerging alerts on 8 datasets.
- [x] **Explainable timeline and graph path, counter-evidence and alternative explanations.**
- [x] **Audit trail** of records, graph changes, reasoning and reviewer actions. Hash-chained and persistent.
- [~] **Novel pattern discovery** (good to have).

## Engineering fixes (ISS-01..28): survived the merge (verified by `test_audit_regressions.py`)
- [x] **Fixed:**
  - ISS-01: 90K test passes.
  - ISS-02 / 03: audit and reviews persist.
  - ISS-04: observed-day release.
  - ISS-05: targeted contradiction.
  - ISS-06: concern gate.
  - ISS-07: complete KG.
  - ISS-09 / 10: no runtime labels; challenge evaluation.
  - ISS-11: lock.
  - ISS-12: 409 on future days.
  - ISS-13: upload validation.
  - ISS-14, ISS-17 (alternative explanations), ISS-20, ISS-26, ISS-27, ISS-28.
- [~] **Partial:**
  - ISS-08: one risk family.
  - ISS-15: no lifecycle retention.
  - ISS-16: the merge added auth/RBAC; no rate limiting.
- [ ] **Deferred:** ISS-21 / 22 (payload size). ISS-25 is cosmetic (Cytoscape warning).

## This workstream
- [x] **Overview first-run page** built from the live dataset catalogue. Fixed the missing hero icon and the "Run to Day 0" label.
- [x] **Dynamic dataset generation:**
  - Data Explorer → *Generate a synthetic dataset* runs `generate_dataset_cli.py` through `POST /api/datasets/generate`.
  - Seeded runs are reproducible; the same seed gives the same parameters and volume (tested).
  - Each run passes the 13 QA checks, gets a ZIP and flat-CSV download, and keeps labels in `_eval_only`.
  - Generated datasets are discovered automatically.
- [x] **Held-out datasets:** 3 under `data/holdout/`, generated after the thresholds were frozen. 3/3 pass and none was used for tuning.
- [x] **Baselines and ablations:**
  - `GET /api/eval/compare` runs over every labelled challenge folder, with no fixed version list.
  - Evaluation Lab shows a visual table: pass bars, false-alert bars and a pass/fail day cell per dataset.
- [x] **One engine, thresholds and weights for every dataset:** frozen config throughout.
- [ ] **Genuinely different risk families in the generator** (settlement backlog, OTP/auth degradation, vendor SLA…). Not done: it needs new generator mechanisms plus engine-side validation, which could not be done safely before the freeze.

## Optional backlog (not started; needs approval)
- New risk-family generators.
- Evidence sensitivity / counterfactual analysis.
- SSE live updates.
- Semantic-zoom graph levels beyond the current abstract map.
- Rate limiting and a threat model doc.
- Lifecycle-aware retention.
