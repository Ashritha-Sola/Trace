# Trace — Temporal Emergence of Enterprise Risk (UC04 · Team T20)

Trace replays enterprise risk signals day by day. It builds a typed knowledge graph from them and flags **when disconnected weak signals start to become an emerging risk**. It does this early, with cited evidence, and without treating every unusual event as a crisis.

## Table of Contents
- [Problem](#problem)
- [Solution](#solution)
- [Architecture](#architecture)
- [How to run](#how-to-run)
- [Using your own data](#using-your-own-data)
- [Configuration](#configuration)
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
Trace is a replayable intelligence engine with an analyst workspace on top.

- **Day-by-day replay with no leakage.** A simulated clock processes one day of records at a time. Every view is "as known on day *d*". Analysts can browse earlier days read-only to see exactly what was knowable then.
- **Computed from your data.** Upload a dataset and Trace learns its quiet baseline (per service, hour and weekday) from the data itself, then extracts deviation signals and discrete events. No tuning constant lives in code: every cutoff and weight is in [`code/src/config/`](code/src/config/).
- **Typed knowledge graph.** Applications, controls, processes, objectives and records are connected by edges whose provenance is recorded: *reference*, *observed*, *derived* or *inferred*. Records are linked only when **structural overlap and semantic similarity agree**, which suppresses coincidental noise.
- **Temporal scoring.** Each candidate cluster is scored over a rolling window. The score adds weighted signals (volume, source diversity, severity trend, persistence, graph connectedness, acceleration) and subtracts penalties for contradiction, incompleteness and reporting delay. Every hypothesis gets one of four states: **emerging**, **ambiguous**, **novel pattern** or **not raised**, with an explainable score breakdown, counter-evidence, open questions, blast radius and exposed business objectives.
- **Hypothesis lineage.** Hypotheses keep a stable identity across days, so their trajectory can be tracked, from first signal to emerging to fading.
- **Grounded AI assistant.** A multi-turn chat and per-hypothesis narratives that cite record IDs. A **Citation Guard** removes any sentence that cites an ID outside the evidence store. Any OpenAI-compatible model works (including a local Ollama); without one, answers are deterministic and fully offline. Administrators configure it in **Settings → Assistant**.
- **Human-in-the-loop review on two clocks.** Each decision (escalate, accept, monitor, resolved, not faulty, dismiss) records the assessment day and the day it was made, plus the signed-in reviewer. Decisions never change scores or thresholds.
- **Accounts and a dataset library in PostgreSQL.** Sign-in with admin and analyst roles; every uploaded dataset is stored byte-for-byte so it can be reloaded and recomputed later.
- **Tamper-evident audit.** Seeds, replay steps, graph updates, reasoning outputs, chat questions, sign-ins, uploads and reviewer actions go into a SHA-256 hash-chained log, verifiable from the UI.
- **Isolated evaluation.** Ground-truth labels are used only by the Evaluation Lab, which replays the dataset separately and scores detection timing against acceptable windows.

**Core analyst flow** (UI at `/`):
1. **Overview**: the risk posture on the viewed day.
2. **Risk Inbox**: a prioritised triage queue.
3. **Investigation**: Assessment, Evidence, Trajectory, Graph and Ask tabs, plus the review decision.
4. **Knowledge Graph**: semantic zoom from layers to entities to evidence, plus blast radius and paths.
5. **Temporal**: hypothesis lifespans across the replay.
6. **Assistant**: plain-language questions about the viewed day, answered with cited records.
7. **Data Explorer**: search records; upload, load or delete datasets.
8. **Decisions & Audit**: the review journal and hash-chain verification.
9. **Evaluation Lab**: scores the detector against ground truth.
10. **Settings**: account, users (admin) and the AI assistant configuration.

## Architecture
The diagram is in [`artifacts/arch/architecture.svg`](artifacts/arch/architecture.svg) (PNG: [`architecture.png`](artifacts/arch/architecture.png)).

![Architecture](artifacts/arch/architecture.png)

Data flows as follows:
1. Datasets (challenge CSV folders on disk, uploads, or JSON) are turned into canonical evidence records by the ingestion adapter, using baselines learned from the data and cutoffs from `config/`.
2. The **replay engine** releases one day at a time into the **knowledge graph** (NetworkX). The **semantic linker** adds hybrid links gated by structural overlap.
3. The **temporal engine** scores candidate clusters over a rolling window and emits hypotheses with stable lineage IDs.
4. The **narrator, assistant and Citation Guard** explain each hypothesis using only verified evidence.
5. A single **FastAPI** service exposes day-scoped endpoints plus explicit actions (replay, review, upload, chat) behind sign-in, and serves the **vanilla-JS analyst UI** (Cytoscape for the graph).
6. **PostgreSQL** stores users, sessions, the dataset library and assistant settings. The graph and scores stay in memory and are rebuilt from the stored records.
7. Every engine step and user action goes to the **hash-chained audit log**. The **evaluation harness** runs on its own replay and is the only component that reads ground-truth labels.

## How to run

**With PostgreSQL (recommended)**
```bash
git clone <this-repo-url>
cd <this-repo>
cp .env.example .env          # set POSTGRES_PASSWORD; optionally LLM_API_KEY, TRACE_ADMIN_*
docker compose up --build
# → open http://localhost:8080/   (health: http://localhost:8080/api/health)
```
The first account you create becomes the administrator. After that, sign-up is closed and admins create analyst accounts in **Settings → Users** (or set `TRACE_ALLOW_REGISTRATION=true`). To create the admin non-interactively, set `TRACE_ADMIN_USERNAME` and `TRACE_ADMIN_PASSWORD`.

**Single container (no PostgreSQL)**
```bash
docker build -t trace .
docker run --env-file .env.example -p 8080:8080 trace
```
Without `DATABASE_URL` the same schema is kept in a SQLite file in the container's state directory.

**First steps in the UI**
1. Sign in (or create the first account).
2. Open **Data Explorer → Datasets** and load a dataset, for example `datasets/main`, with **Load & replay all days**, or upload your own (below).
3. Use the ‹ › day stepper (or the `[` `]` keys) to view any processed day, or **Step** / **Run to Day N** in the top bar to replay live.

**Tests**
```bash
# Inside the image, offline (as the organisers run them)
docker run --rm --network=none trace python -m pytest

# Or locally
cd code
pip install -r requirements.txt
python -m pytest                              # backend + API tests (config in code/pytest.ini)
node --test "test/frontend/*.test.mjs"        # frontend unit tests (Node 20+)
```
Tests run with SQLite and authentication off by default (`code/test/conftest.py`); the auth tests switch it on for their own app instance.

**Run locally without Docker**
```bash
cd code && pip install -r requirements.txt
cd src && TRACE_AUTH_ENABLED=false uvicorn backend.app.main:app --host 0.0.0.0 --port 8080
# add DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/trace to use PostgreSQL
```

**Evaluation**
- From the UI: **Evaluation Lab → Run evaluation**.
- From the command line: `cd code/src && python evaluate.py --versions data/datasets --json`.
- **Baselines and ablations:** Evaluation Lab → *Run comparison*. This scores two simple baselines, the full model and four one-component-removed ablations on every labelled challenge folder (official A–E, `data/holdout/`, and generated datasets) with the same protocol.
- **Held-out data:** `code/src/data/holdout/` holds three versions generated with fresh seeds after the thresholds were frozen. They were never used for tuning.

**Generate a dataset**
- In the app: **Data Explorer → Datasets → Generate a synthetic dataset**. Pick a seed (the same seed reproduces the same dataset) and a scenario. This runs `code/src/generate_dataset_cli.py`.
- The new folder appears in the dataset list, with a ZIP and a flat CSV to download. Its labels go to a sibling `_eval_only/` folder and are read only by the Evaluation Lab.
- From the command line: `cd code/src && python generate_dataset_cli.py [--seed N] [--risk|--no-risk] [--into-app]`.

With thresholds frozen after tuning on `main`, all five dataset versions pass:

| Version | Expected | Detected (window) | False alerts |
|---|---|---|---|
| main | emerging on SVC-CARD-GW | Day 41 (39–63) | 0 |
| reseed | emerging, different noise | Day 41 (39–63) | 0 |
| shifted | emerging on SVC-PROC-ADP, later | Day 55 (53–77) | 0 |
| null | nothing should reach *emerging* | — | 0 |
| hard | weaker signal, a data source removed | Day 41 (39–63) | 0 |

**Known limitations**
- In the `null` version the final state is *ambiguous* (not *emerging*): 4 off-target ambiguous insight-days on `SVC-TOK-VLT` request human review instead of staying completely silent.
- The schema is created on startup; there are no migrations yet (add Alembic before changing tables in production).

**Repository layout**
```
code/src/backend/app   FastAPI service + engine (ingestion, uploads, replay, graph, semantics, temporal,
                       narrator, assistant, auth, db, audit, eval)
code/src/frontend      Analyst UI (HTML/CSS/JS modules, vendored Cytoscape, self-hosted IBM Plex fonts)
code/src/config        All tuning: thresholds, signal extraction, failure modes, column mapping, assistant (YAML)
code/src/data          Synthetic datasets used by the app (datasets/main, hard, null, reseed, shifted, …)
code/src/*.py          CLI tools: pyseed (seeding), evaluate (cross-version evaluation), dataset generator, data reviewer
code/test              pytest suite (+ test/frontend Node unit tests)
artifacts/             Architecture diagram and demo link
docs/                  Problem statement, organisers' data/FAQs, deck, and project docs (docs/project)
docker-compose.yml     Trace + PostgreSQL
```

## Using your own data
In **Data Explorer → Datasets → Upload a dataset** you can select:
- **All CSV files of a dataset at once** (multi-select), in the challenge layout: `services.csv`, `relationships.csv`, `service_telemetry.csv` and `incidents.csv` are required; `authorization_aggregates.csv`, `security_fraud_alerts.csv`, `customer_impact.csv`, `control_tests.csv`, `issues.csv`, `controls.csv`, `risks.csv` are used when present. Baselines are learned from the uploaded telemetry and the baseline window adapts to the timeline's length.
- **A ZIP** of such a folder (nested one level is fine; `_eval_only/` and hidden files are ignored).
- **One flat records file** (CSV, JSON, JSONL) with any column names covered by [`config/column_mapping.yaml`](code/src/config/column_mapping.yaml), e.g. `ticket_id, artifact_type, event_date, summary, priority, application`. Day indices are computed from the file's own dates and severities from its own labels.

After upload you get a parse summary (adapter used, evidence records per type, days covered). The files are saved in the dataset library, so the dataset can be reloaded later from **Datasets**; identical re-uploads are de-duplicated. The same is available over the API: `POST /api/seed/upload` with one or more `files` form fields.

## Configuration
| Where | What |
|---|---|
| [`code/src/config/signal_extraction.yaml`](code/src/config/signal_extraction.yaml) | Baseline window, z-score weights and cutoffs, burst multipliers, delay rules, severities |
| [`code/src/config/thresholds.yaml`](code/src/config/thresholds.yaml) | Scoring weights, decision thresholds, penalties, score-shaping and graph constants |
| [`code/src/config/failure_modes.yaml`](code/src/config/failure_modes.yaml) | Failure-mode taxonomy (dataset risk themes are added automatically) |
| [`code/src/config/column_mapping.yaml`](code/src/config/column_mapping.yaml) | Column aliases and type/severity vocabularies for flat files |
| [`code/src/config/assistant.yaml`](code/src/config/assistant.yaml) | AI assistant defaults; admins override them at runtime in **Settings → Assistant** |
| [`.env.example`](.env.example) | Environment: database, authentication, upload limit, LLM endpoint and key |

**AI assistant.** Defaults come from `assistant.yaml` (Gemini via `https://generativelanguage.googleapis.com/v1beta/openai` + `gemini-3.5-flash-lite`), then `LLM_BASE_URL` / `LLM_MODEL`, then admin overrides saved in the database. Editable: on/off, endpoint, model, whether a key is required, temperature, max tokens, timeout, conversation memory, Citation Guard mode (`strict` or `lenient`) and both prompts. **Test connection** checks the endpoint. The API key is only ever read from `LLM_API_KEY` in the environment. For a fully local model, point the endpoint at Ollama (`http://host.docker.internal:11434/v1`) and turn off *Endpoint needs an API key*.

Models, prompts, rules and safeguards are described in [`docs/project/AI_SAFEGUARDS.md`](docs/project/AI_SAFEGUARDS.md).

## Tech stack
- **Frontend:** vanilla JavaScript ES modules, hand-built SVG charts, Cytoscape.js 3.35 (vendored), IBM Plex Sans/Mono (self-hosted, OFL). No build step and no CDN, so it works offline.
- **Backend:** Python 3.12, FastAPI + Uvicorn, Pydantic v2, NetworkX (graph, Louvain communities), scikit-learn (hashing n-gram vectors and TF-IDF for semantic similarity), pandas/numpy.
- **Database:** PostgreSQL 16 via SQLAlchemy 2 + psycopg 3 (users, sessions, dataset library, settings); SQLite fallback for offline runs and tests. Engine state (graph, scores) is in memory; the audit log is a hash-chained JSONL file in the state directory (`TRACE_STATE_DIR`).
- **AI:** optional OpenAI-compatible chat model for narration and chat; optional sentence-transformer (MiniLM) embeddings (`code/requirements-ml.txt`).
- **Ops:** Docker (non-root user, `HEALTHCHECK` on `/api/health`) and Docker Compose.

## Security
- **Secrets/config:** configuration comes from environment variables listed in [`.env.example`](.env.example). `.env` is git-ignored; no keys are committed or baked into the image. The app runs fully offline with no keys set. The LLM key cannot be set or read through the API.
- **Authentication:** every `/api` endpoint except health and sign-in requires a session. Passwords are hashed with PBKDF2-SHA256 and a per-user salt; session tokens are random and stored only as SHA-256 hashes; the browser session is an HttpOnly, SameSite=Strict cookie (`TRACE_COOKIE_SECURE=true` behind HTTPS). Changing a password signs out other sessions. Roles: `admin` and `analyst`.
- **Data:** all datasets are **synthetic**. No real personal or customer data is used.
- **Integrity:** the audit trail is SHA-256 hash-chained and verifiable (`GET /api/audit/verify`); the signed-in user is the reviewer of record; ground-truth labels are isolated from detection.
- **App hardening:** non-root container; PostgreSQL is not published to the host; CORS is same-origin unless `TRACE_CORS_ORIGINS` is set; uploads are size-limited, file names are sanitised and zips are extracted zip-slip-safe; dataset selection only accepts IDs discovered on disk or in the library; the UI escapes all API-provided text; destructive actions need explicit confirmation.

## Team
The team is listed in [`submission.yaml`](submission.yaml) (team T20):
- [Ashritha Sola](https://github.com/Ashritha-Sola): API, Frontend & Deployment Lead
- [KanishCodes](https://github.com/KanishCodes): Ingestion & Audit Lead
- [Jackdope](https://github.com/Jackdope): AI & Knowledge Graph Lead
- [manasa-0715](https://github.com/manasa-0715): Temporal Detection & Evaluation Lead
- [naurinshabeer](https://github.com/naurinshabeer): Data & Schema Lead
