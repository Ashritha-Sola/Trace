# Risk Radar — Architecture & Data Flow

## Five-Layer Architecture

1. **Ingestion & Replay Engine (`ingestion.py`, `replay.py`, `pyseed.py`)**
   Normalizes heterogeneous artifact streams (`issue`, `ore`, `incident`, `control_failure`, `defect`, `kri`) into canonical `Record` objects with chronological day indices and feeds them day-by-day through a replayable simulated clock.
2. **Typed Knowledge Graph (`graph.py`)**
   Incrementally constructs a NetworkX graph containing `record`, `application`, `control`, `process`, `business_unit`, `failure_mode`, and `risk_theme` nodes.
3. **Hybrid Semantic + Structural Linking (`semantics.py`, `graph.py`)**
   Creates `HYBRID_LINK` edges between two records **only** when both structural entity overlap (shared app, control, process, or failure mode) and semantic description similarity agree, preventing false alerts from coincidentally similar wording across unrelated systems.
4. **Temporal Reasoning Engine (`temporal.py`)**
   Over a rolling $N$-day window per candidate cluster, computes `volume`, `source_diversity`, `severity_trend`, `persistence`, `graph_connectedness`, and `acceleration`, minus penalties for `contradiction`, `incompleteness`, and `delay`. Outputs a three-state decision (`emerging`, `ambiguous`, or `none`), trajectory projection, blast radius, and Louvain novel communities.
5. **Grounded Narration, Human Review & Tamper-Evident Audit (`narrator.py`, `audit.py`)**
   Generates narratives verified by a strict Citation Guard (no ungrounded IDs permitted), routes all insights to a human reviewer queue (`Accept` / `Dismiss` / `Escalate`), and appends every state transition to a SHA-256 hash-chained JSONL audit log.

## Data-Flow Diagram

```mermaid
flowchart LR
    A["CSV / JSON / ZIP / challenges.txt"] --> B["pyseed & Ingestion Normalizer"]
    B --> C["Replay Engine (Day d Clock)"]
    C --> D["Typed Knowledge Graph (NetworkX)"]
    C --> E["Semantic Engine (MiniLM / TF-IDF)"]
    E -->|"Hybrid Link Gate"| D
    D -->|"Candidate Clusters + Daily Diff"| F["Temporal Engine (Rolling Window N)"]
    F -->|"Emerging / Ambiguous / None + Louvain Novelty"| G["Grounded Narrator + Citation Guard"]
    G --> H["Dashboard & Human Reviewer Queue"]
    H -->|"Accept / Dismiss / Escalate"| I["SHA-256 Hash-Chained Audit Log"]
    C --> I
    D --> I
    F --> I
```
