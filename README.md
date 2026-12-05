# Risk Radar — UC04 Temporal Emergence Intelligence

**Wells Fargo Code"IT"On Hackathon 2026 — UC04: Detecting Risk Signals That Develop Over Time**

Risk Radar is a deterministic, explainable, Knowledge Graph- and Temporal-Reasoning-based early-warning system. It ingests timestamped risk and operational artifacts (`issue`, `ore`, `incident`, `control_failure`, `defect`, `kri`) day by day, links related evidence across sources in an evolving typed NetworkX Knowledge Graph, detects emerging risks within target detection windows, suppresses uncorrelated noise with `"Why NOT"` explanations, flags contradictory/incomplete evidence as **Ambiguous** for human investigation, and records every event in a tamper-evident SHA-256 hash-chained audit log.

> **No Hardcoded Fake Data**: Risk Radar ships clean with zero synthetic demo data baked into the runtime. Use `pyseed.py` (or the dashboard upload button / `POST /api/seed`) to seed your dataset (`challenges.txt`, CSVs, JSON, JSONL, or ZIP), and the Knowledge Graph, temporal timelines, insights, and evaluation metrics are generated dynamically from your seeded data.

---

## Quick Start (Local Python)

```bash
# 1. Activate the virtual environment (or create one with uv/python -m venv)
source .venv/bin/activate

# 2. Seed your dataset using pyseed (e.g. challenges.txt, raw_data.zip, or a CSV folder)
python pyseed.py challenges.txt

# 3. Start the Risk Radar API & Dashboard
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

Open **http://localhost:8000** in your browser.

---

## Quick Start (Docker / One Command)

```bash
docker compose up --build
```

Then seed live against the running container:

```bash
python pyseed.py path/to/your_data_or_challenges.txt --server http://localhost:8000
```

To build with offline `sentence-transformers` (`all-MiniLM-L6-v2`) baked into the image:

```bash
docker build --build-arg INSTALL_ML=true -t risk-radar:ml .
```

---

## Using `pyseed.py`

`pyseed.py` accepts any `.csv`, `.json`, `.jsonl`, `.zip`, directory of CSV/JSON files, or `.txt` (`challenges.txt` formatted as CSV, JSON, or JSONL). Column names are automatically mapped using `config/column_mapping.yaml`.

```bash
# Seed a file or directory locally and run all simulated days
python pyseed.py challenges.txt

# Seed with a separate ground-truth file
python pyseed.py ./raw_data --ground-truth ./ground_truth.csv

# Push live to a running Risk Radar server and keep clock at Day 0 for live scrubbing
python pyseed.py ./raw_data.zip --server http://localhost:8000 --no-run

# Append additional records without clearing existing seeded data
python pyseed.py extra_events.csv --append
```

---

## Running the Evaluation Harness

Evaluate detection accuracy, earliest/latest acceptable day-window compliance, and false-alert rate against ground truth:

```bash
# Evaluate currently seeded data + ground truth
python evaluate.py

# Evaluate directly from a dataset path + ground truth file
python evaluate.py --data ./raw_data --ground-truth ./ground_truth.csv

# Run grid-search threshold tuning
python evaluate.py --tune
```

---

## Running Automated Tests

```bash
pytest -v
```

---

## Project Structure

- `backend/app/schemas.py` — Canonical `Record`, `Insight`, `GraphDiff`, `GroundTruthEntry`, and `AuditEntry` models
- `backend/app/ingestion.py` — Multi-format CSV/JSON/JSONL/ZIP/`challenges.txt` normalizer & schema mapper
- `backend/app/semantics.py` — Deterministic semantic engine (`all-MiniLM-L6-v2` offline when installed, TF-IDF word+char n-gram cosine fallback)
- `backend/app/graph.py` — Typed NetworkX Knowledge Graph, Hybrid Linking, Daily Diffs, Blast Radius, Louvain Novelty Discovery
- `backend/app/temporal.py` — Rolling-window multi-factor scoring, Contradiction/Incompleteness/Delay penalties, Three-State Decision (`emerging` / `ambiguous` / `none`), Trajectory Projection
- `backend/app/narrator.py` — Grounded narrator + strict Citation Guard + optional LLM narration
- `backend/app/audit.py` — Tamper-evident SHA-256 hash-chained JSONL audit log & integrity verifier
- `backend/app/replay.py` — Stateful simulated clock (`step`, `seek`, `run_all`, `reset`) & Graph Q&A
- `backend/app/eval_harness.py` — Scenario-level window evaluation & threshold grid-search tuner
- `backend/app/main.py` — FastAPI REST API + static dashboard host
- `frontend/` — Interactive single-page Risk Radar dashboard (zero external CDN dependencies)
- `config/` — Tunable `thresholds.yaml` and `column_mapping.yaml`
- `docs/` — Architecture, AI Safeguards, and Executive Summary
