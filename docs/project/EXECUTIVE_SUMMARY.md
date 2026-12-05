# Risk Radar (UC04) — Executive Summary

## Business Value
Enterprise operational and technology risks rarely announce themselves as a single catastrophic event. Instead, weak signals—minor defects, isolated control failures, localized incidents, and creeping Key Risk Indicators (KRIs)—accumulate across disconnected systems over days. Traditional point-in-time thresholds and siloed reporting miss these cross-source trajectories until customer or regulatory impact has already occurred.

**Risk Radar** unifies fragmented risk artifacts into an evolving, typed **Knowledge Graph** and scores temporal accumulation day by day. By requiring **both** structural entity linkage and semantic alignment before grouping signals, Risk Radar detects genuine emerging risks early within the target detection window while suppressing coincidental noise with explicit `"Why NOT"` justifications.

## Key Capabilities Delivered
- **Schema-Adaptive Multi-Source Ingestion (`pyseed`)**: Normalizes CSV, JSON, JSONL, ZIP, and `challenges.txt` packs into a unified schema without code changes.
- **Temporal & Graph Reasoning**: Combines rolling-window volume, source diversity, severity slope, persistence, acceleration, and graph connectedness into an explainable confidence breakdown.
- **Uncertainty & Contradiction Handling**: Automatically downgrades clusters containing contradictory control re-tests, missing metadata, or delayed reports to **Ambiguous**, generating targeted `open_questions` for human analysts.
- **Novel Pattern Discovery & Blast Radius**: Applies Louvain modularity to surface unexpected cross-entity communities and maps 1–2 hop neighboring applications/controls/processes at risk.
- **Assurance & Governance**: Enforces a strict Citation Guard on narratives, preserves human-in-the-loop review (`Accept` / `Dismiss` / `Escalate`), and maintains a SHA-256 hash-chained audit trail.

## Known Risks & Limitations
1. **Cold-Start / Sparse Metadata**: Records lacking all entity keys (`app`, `control`, `process`, `failure_mode`) cannot be structurally hybrid-linked; they are penalized for incompleteness and surfaced for manual scoping rather than auto-merged.
2. **Threshold Sensitivity**: Optimal rolling window length and emerging/ambiguous cutoffs depend on organization signal cadence; the included evaluation harness (`evaluate.py --tune`) should be run on a business unit's own labelled history when onboarding it, never on held-out evaluation data.
3. **Offline Embedding Mode**: By default (no PyTorch/sentence-transformers installed), semantic matching uses deterministic word + character n-gram TF-IDF; building the Docker image on Python 3.12 with `INSTALL_ML=true` enables full `all-MiniLM-L6-v2` transformer embeddings offline.

## Next Steps
1. Seed official hackathon scenario packs via `python pyseed.py <dataset>` and validate detection windows with `python evaluate.py`.
2. Tune `config/thresholds.yaml` if needed using `python evaluate.py --tune`.
3. Connect enterprise ticketing/GRC streams (Jira, ServiceNow, Archer/MetricStream) to `POST /api/seed` for continuous daily risk radar monitoring.
