# Risk Radar — Temporal Emergence of Enterprise Risk (UC04 · Team T20)

Risk Radar replays enterprise risk signals day by day. It builds a typed knowledge graph from them and flags **when disconnected weak signals start to become an emerging risk**. It does this early, with cited evidence, and without treating every unusual event as a crisis.

## Table of Contents
- [Problem](#problem)
- [Solution](#solution)
- [Architecture](#architecture)
- [How to run](#how-to-run)
- [Tech stack](#tech-stack)
- [Security](#security)
- [Team](#team)

## Problem
Our use case is [`USE_CASE.md`](USE_CASE.md): *Temporal Emergence: Risk Signals Over Time*. The full statement is in [`docs/Use case/`](docs/Use%20case/).

Risk teams receive incidents, KRIs, control test results, changes and customer-impact signals from separate systems. Any one of these signals looks harmless on its own. Point-in-time thresholds and siloed dashboards miss the case where signals **persist, accelerate, recur or reinforce each other across systems**, so by the time anyone acts, customers or regulators are already affected.

The gap is a tool for **risk analysts and second-line risk owners** that answers three questions as each day's data arrives:
- *Is this becoming a real risk?*
- *How sure are we?*
- *What is the evidence, and what argues against it?*

It must never use information from the future.

## Solution
Risk Radar is a replayable intelligence engine with an analyst workspace on top.

- **Day-by-day replay with no leakage.** A simulated clock processes one day of records at a time. Every view is "as known on day *d*". Analysts can browse earlier days read-only to see exactly what was knowable then.
- **Typed knowledge graph.** Applications, controls, processes, objectives and records are connected by edges whose provenance is recorded: *reference*, *observed*, *derived* or *inferred*. Records are linked only when **structural overlap and semantic similarity agree**, which suppresses coincidental noise.
- **Temporal scoring.** Each candidate cluster is scored over a rolling window. The score adds weighted signals (volume, source diversity, severity trend, persistence, graph connectedness, acceleration) and subtracts penalties for contradiction, incompleteness and reporting delay. Every hypothesis gets one of four states: **emerging**, **ambiguous**, **novel pattern** or **not raised**. It also gets an explainable score breakdown, counter-evidence, open questions, blast radius and exposed business objectives.
- **Hypothesis lineage.** Hypotheses keep a stable identity across days, so their trajectory can be tracked, from first signal to emerging to fading.
- **Grounded explanations.** Narratives and Q&A answers cite record IDs, and a **Citation Guard** checks each one against the evidence store. An LLM is optional; without one, narration is deterministic and works offline.
- **Human-in-the-loop review on two clocks.** Each decision (escalate, accept, monitor, resolved, not faulty, dismiss) records both the assessment day and the day it was made. A decision made later is labelled *retrospective* and is hidden from views of earlier days. Decisions never change scores or thresholds.
- **Tamper-evident audit.** Seeds, replay steps, graph updates, reasoning outputs and reviewer actions go into a SHA-256 hash-chained log, which can be verified from the UI.
- **Isolated evaluation.** Ground-truth labels are used only by the Evaluation Lab. It replays the dataset separately and scores detection timing against acceptable windows.

**Core analyst flow** (UI at `/`):
1. **Overview**: the risk posture on the viewed day.
2. **Risk Inbox**: a prioritised triage queue.
3. **Investigation**: four tabs plus a decision panel.
   - *Assessment*: score breakdown, counter-evidence and open questions.
   - *Evidence*: a timeline that drills down to source records.
   - *Trajectory*: confidence plotted against the thresholds.
   - *Ask*: questions answered with cited records.
   - *Decision*: record a review decision.
4. **Knowledge Graph**: semantic zoom from layers to entities to the evidence attached to entities in view, plus blast radius and paths.
5. **Temporal**: hypothesis lifespans across the replay.
6. **Data Explorer**: search records and switch or upload datasets.
7. **Decisions & Audit**: the review journal and hash-chain verification.
8. **Evaluation Lab**: scores the detector against ground truth.

## Architecture
The diagram is in [`artifacts/arch/architecture.svg`](artifacts/arch/architecture.svg) (PNG: [`architecture.png`](artifacts/arch/architecture.png)).

![Architecture](artifacts/arch/architecture.png)

Data flows as follows:
1. Datasets (challenge CSV folders, uploads or JSON) are normalised into canonical records by the ingestion adapter.
2. The **replay engine** releases one day at a time into the **knowledge graph** (NetworkX). The **semantic linker** adds hybrid links that are gated by structural overlap.
3. The **temporal engine** scores candidate clusters over a rolling window and emits hypotheses with stable lineage IDs.
4. The **narrator and Citation Guard** explain each hypothesis using only verified evidence.
5. A single **FastAPI** service exposes everything as read-only, day-scoped endpoints, plus explicit actions (replay, review, dataset select). It also serves the **vanilla-JS analyst UI**, which uses Cytoscape for the graph.
6. Reviewer actions and every engine step go to the **hash-chained audit log**.
7. The **evaluation harness** runs on its own replay and is the only component that reads ground-truth labels.

## How to run
```bash
# Clone
git clone <this-repo-url>
cd <this-repo>

# Build & run (Docker)
docker build -t risk-radar .
docker run --env-file .env.example -p 8080:8080 risk-radar
# → open http://localhost:8080/   (health: http://localhost:8080/api/health)
```

The container starts with no dataset loaded:
1. Open **Data Explorer → Datasets**.
2. Pick a dataset, for example `datasets/main`, and click **Load & replay all days**.
3. Use the ‹ › day stepper (or the `[` `]` keys) to view any processed day.
4. Alternatively, use **Step** or **Run to Day N** in the top bar to replay live.

**Tests**
```bash
# Inside the image, offline (as the organisers run them)
docker run --rm --network=none risk-radar python -m pytest

# Or locally
cd code
pip install -r requirements.txt
python -m pytest                              # backend + API tests (config in code/pytest.ini)
node --test "test/frontend/*.test.mjs"        # frontend unit tests (Node 20+)
```

**Run locally without Docker**
```bash
cd code && pip install -r requirements.txt
PYTHONPATH=src uvicorn backend.app.main:app --host 0.0.0.0 --port 8080
```

**Evaluation**
- Run it from the UI: **Evaluation Lab → Run evaluation**.
- Or from the command line: `cd code/src && python evaluate.py --versions data/datasets --json`.

**Scale test**
The 90K-record scale/performance test (`test_90k_records_scale_performance`) runs in the default suite and completes in about 25 s against its 30 s budget in the Docker image.

**Known limitations**
- The null version shows 4 *ambiguous* (not emerging) insight-days from single-domain security bursts on one service. These are review prompts, not alerts.
- Engine state (records, graph, insights) is rebuilt from the seeded files on restart. Reviews, the review journal and the replay clock persist per dataset in `engine_state.json`; graph history has no retention limit.
- The default image uses hashing n-gram semantics. Transformer embeddings need `INSTALL_ML=true` and a pre-downloaded model.

**Repository layout**
```
code/src/backend/app   FastAPI service + engine (ingestion, replay, graph, semantics, temporal, narrator, audit, eval)
code/src/frontend      Analyst UI (HTML/CSS/JS modules, vendored Cytoscape, self-hosted IBM Plex fonts)
code/src/config        Thresholds and column mappings (YAML)
code/src/data          Synthetic datasets used by the app (datasets/main, hard, null, reseed, shifted, …)
code/src/*.py          CLI tools: pyseed (seeding), evaluate (cross-version evaluation), dataset generator, data reviewer
code/test              pytest suite (+ test/frontend Node unit tests)
artifacts/             Architecture diagram and demo link
docs/                  Problem statement, organisers' data/FAQs, deck, and project docs (docs/project)
```

## Tech stack
- **Frontend:** vanilla JavaScript ES modules, hand-built SVG charts, Cytoscape.js 3.35 (vendored), IBM Plex Sans/Mono (self-hosted, OFL). No build step and no CDN, so it works offline.
- **Backend:** Python 3.12, FastAPI + Uvicorn, Pydantic v2, NetworkX (graph, Louvain communities), scikit-learn (hashing n-gram vectors and TF-IDF for semantic similarity), pandas/numpy.
- **Database:** none required. Engine state is in memory. The audit log and seeded records are JSONL files in the state directory (`RISK_RADAR_STATE_DIR`).
- **Other:**
  - Optional sentence-transformer (MiniLM) embeddings (`code/requirements-ml.txt`); without them, the default hashing n-gram backend is used.
  - Optional OpenAI-compatible LLM for narration (`LLM_API_KEY` / `OPENAI_API_KEY`). Every narrative passes the Citation Guard either way.
  - Docker (non-root user, `HEALTHCHECK` on `/api/health`).

## Security
- **Secrets/config:** all configuration comes from environment variables, which are listed in [`.env.example`](.env.example). Only `APP_PORT` is required and every other variable is optional. `.env` is git-ignored, and no keys are committed or baked into the image. The app runs fully offline with no keys set.
- **Data:** all datasets are **synthetic**. No real personal or customer data is used. Records carry entity and system identifiers, not personal information.
- **Integrity:**
  - The audit trail is SHA-256 hash-chained and can be verified (`GET /api/audit/verify`).
  - Reviewer decisions are recorded with the evidence fingerprint they were made on.
  - Ground-truth labels are isolated from detection.
- **App hardening:**
  - The container runs as a non-root user.
  - The UI escapes all API-provided text by default.
  - Dataset selection only accepts IDs discovered on disk, which rules out path traversal.
  - Destructive actions (dataset load, replay reset, noise injection) need explicit confirmation.

## Team
The team is listed in [`submission.yaml`](submission.yaml) (team T20):
- [Ashritha Sola](https://github.com/Ashritha-Sola): *role to be added*
- [KanishCodes](https://github.com/KanishCodes): *role to be added*
- [Jackdope](https://github.com/Jackdope): *role to be added*
- [manasa-0715](https://github.com/manasa-0715): *role to be added*
- [naurinshabeer](https://github.com/naurinshabeer): *role to be added*
