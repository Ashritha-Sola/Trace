# Test Results: Expected Outcomes (UC04 Temporal Emergence)

Run date: 2026-12-06.

**Environment:** the repository Docker image, run offline (`docker run --network=none`). Detection thresholds are frozen in `code/src/config/thresholds.yaml` and were not tuned on the evaluation labels.

**Reproduce:**
- `cd code/src && python evaluate.py --versions data/datasets`
- `python -m pytest -q` from `code/`
- In the app: **Evaluation Lab → Run evaluation**

## 1. Cross-version detection (official datasets)

Labels are read only by the evaluator, from `data/datasets/_eval_only/<version>_eval.json`. The replay engine never sees them. Scenario columns are also stripped at ingestion.

| Version | Risk present | Acceptable window | First *emerging* insight | False emerging alerts | Off-target ambiguous insight-days | Result |
|---|---|---|---|---|---|---|
| main | yes | Days 39–63 | **Day 41** | 0 | 9 | PASS |
| reseed (different random seed) | yes | Days 39–63 | **Day 41** | 0 | 0 | PASS |
| shifted (risk starts 14 days later) | yes | Days 53–77 | **Day 55** | 0 | 12 | PASS |
| null (no risk, decoys only) | no | n/a | none | 0 | 4 | PASS |
| hard (weaker, noisier signal) | yes | Days 39–63 | **Day 41** | 0 | 6 | PASS |

"Off-target ambiguous insight-days" counts *ambiguous* or *unknown pattern* assessments, summed over days, that do not involve the labelled risk services. They are review prompts, not alerts, and are reported so the noise level is visible.

## 2. Expected Outcomes

| Outcome | Result | Evidence |
|---|---|---|
| **1. True temporal emergence** is detected inside the reasonable window, with risk, entities, timeline and graph path | Met on 4/4 risk versions | Table §1. The first assessment is *ambiguous* at Days 37–39. It becomes *emerging* at Day 41 once failing evidence spans 3+ artifact types over 3+ days. The insight cites its records, the KG path from service to control to risk to objective, and alternative explanations, such as change CHG-0042 (connection-pool tuning, Day 34). |
| **2. No material emergence** raises no unsupported insight | Met: 0 false emerging alerts in all five versions | Null version: no emerging insight. 4 ambiguous insight-days come from single-domain security bursts on one service, so they ask for review and do not alert. The concern gate stops passing tests and one-off events from forming patterns (`test_official_versions_pass_with_bounded_false_ambiguity`). |
| **3. Ambiguous evidence** gives an uncertain result and asks for human investigation | Met | A targeted re-test that passes after failures marks the pattern *ambiguous*. It shows counter-evidence and open questions and needs analyst review (`test_true_emergence_and_noise_suppression_and_ambiguity`, `test_routine_pass_does_not_contradict_but_targeted_retest_does`). A routine pass recorded before the concern is shown as context only. |
| **4. Novel pattern** (good to have) | Partial | Louvain communities with no catalogued failure mode are reported as *unknown pattern* only when the community itself passes the concern gate. |

## 3. Engineering tests (pytest, 49 tests, all passing)

- **Temporal causality.** Records are released on their *observed* day. Statistical baselines learn only from the warm-up period. Nothing later than the replay clock is ever read, and reading a future day returns 409.
- **Ground-truth isolation.** No scenario label appears in any runtime API payload. Evaluation matches insights by evidence and entities only.
- **Knowledge graph.** All 42 rows of `relationships.csv` appear as reference edges, with no isolated nodes.
- **Scale.** 90,000 records are replayed in about 25 s (budget 30 s).
- **Audit and reviews.**
  - The hash chain stays intact across dataset switches.
  - Reviews and the replay clock survive a restart.
  - 12 concurrent replay requests are serialised.
- **Input safety.** Invalid uploads return 415, 413 or 422 and leave the active dataset unchanged. Text inputs have length limits.
- **UI.** 18 Node unit tests pass. A browser smoke test of all 8 pages shows no API or page errors.

## 4. Known limitations

- Validation covers one synthetic risk family (contention → authorization reliability) across five dataset variants. Generalisation to other families is not yet shown.
- Issue and control-test history from before Day 0 is not ingested. Change/release and business events are shown as alternative explanations but do not change the score.
- "Confidence" is a weighted evidence score, not a calibrated probability.
- No authentication, role-based access or rate limiting (prototype). The engine state is single-process.
- Open issues have no lifecycle-aware retention: evidence leaves the 7-day window regardless of status.
