# Test Results: Expected Outcomes (UC04 Temporal Emergence)

Run date: 2026-12-06, on the merged implementation.

**Environment:** the repository Docker image, run offline (`--network=none`). Thresholds are frozen in `code/src/config/thresholds.yaml` and were not tuned on held-out data.

**Reproduce:**
- `cd code && python -m pytest -q`
- `cd code/src && python evaluate.py --versions data/datasets`
- In the app: **Evaluation Lab → Run evaluation / Run comparison**

## 1. Software tests

- **pytest:** 72 passed, 0 failed, 0 skipped, including the 90K-record scale test. This was run by the organiser self-check, with no internet access.
- **Node UI unit tests:** 18 passed.
- **Organiser self-check:** all items pass except the demo link (team action).

## 2. Detection results: full model, frozen thresholds

| Dataset | Kind | Risk | Window | First *emerging* | False emerging alerts | Result |
|---|---|---|---|---|---|---|
| datasets/main | official | yes | Days 39–63 | Day 41 | 0 | PASS |
| datasets/reseed | official | yes | Days 39–63 | Day 41 | 0 | PASS |
| datasets/shifted | official | yes | Days 53–77 | Day 55 | 0 | PASS |
| datasets/hard | official | yes | Days 39–63 | Day 41 | 0 | PASS |
| datasets/null | official | no | n/a | none | 0 | PASS |
| holdout/holdout_gw_weak | held-out (seed 482617, weak signal 0.75) | yes | Days 50–74 | Day 52 | 0 | PASS |
| holdout/holdout_proc_dropalerts | held-out (seed 731905, processor adapter, security alerts missing) | yes | Days 53–77 | Day 55 | 0 | PASS |
| holdout/holdout_null | held-out (seed 905338) | no | n/a | none | 0 | PASS |

The held-out versions were generated with fresh seeds after the thresholds were frozen, and nothing was changed after scoring them.

## 3. Baselines and ablations (8 labelled datasets, same protocol)

**Protocol:** the first alert touching the labelled risk services must fall inside the window. Every alert-day not touching them counts as a false alert.

| Method | Datasets passed | False alert-days |
|---|---|---|
| Baseline: single record with severity ≥ 4 | 0 of 8 | 237 |
| Baseline: ≥ 3 signals on one service in a day | 8 of 8 | 0 |
| **Full model** | **8 of 8** | **0** |
| Ablation: no temporal accumulation (1-day window) | 2 of 8 (only the no-risk sets) | 0 |
| Ablation: no persistence / source-diversity gates | 5 of 8 (fires too early on main, shifted and holdout_proc_dropalerts) | 0 |
| Ablation: no contradiction penalty | 8 of 8 | 0 |
| Ablation: graph connectedness removed from the score | 8 of 8 | 0 |

**What this shows, and what it does not:**
- Temporal accumulation and the persistence/diversity gates are what make detection timely without firing too early.
- A single-signal severity rule is unusable: it fails every dataset and raises 237 false alert-days.
- A simple daily-count rule also passes this risk family and detects about 2 days earlier. Its alerts carry no explanation, counter-evidence or business-impact path.
- Removing the contradiction penalty or the graph-connectedness score does not change the outcome on these datasets. Their value here is explanation and ambiguity handling, not timing.
- All datasets come from one risk family (contention → authorization reliability), with different seeds, services, start days, strengths, missing sources and decoys. That is not yet independent generalisation to other risk families.

## 4. Expected Outcomes

| Outcome | Result |
|---|---|
| 1. True temporal emergence inside the window, explained | Met on 6/6 risk datasets. Insights cite records, graph paths and alternative explanations. |
| 2. No material emergence: no unsupported insight | Met on 2/2 no-risk datasets: 0 emerging alerts (some ambiguous review prompts). |
| 3. Ambiguous evidence: uncertainty plus human investigation | Met. A targeted passing re-test after failures gives *ambiguous*, with counter-evidence and open questions. |
| 4. Novel patterns (good to have) | Partial. Shown as *unknown pattern* when the community passes the concern gate. |

## 5. Known limitations

- One synthetic risk family. The generator varies parameters within it, but does not yet produce other failure mechanisms.
- A full comparison run takes about 90–100 s for 8 datasets. It is cached per dataset fingerprint.
- "Confidence" is a weighted evidence score, not a calibrated probability.
- Open issues have no lifecycle-aware retention, and history from before Day 0 is not ingested.
