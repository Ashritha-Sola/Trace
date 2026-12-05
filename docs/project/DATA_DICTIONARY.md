# Synthetic Dataset Design & Data Dictionary (`data/datasets/`)

## 1. Scenario Design Proposal (Digital Payments Domain)

1. **Business Objective at Risk**: `OBJ-AUTH` — *Authorize legitimate card payments reliably* (supporting digital payment completion and customer trust).
2. **Emerging-Risk Hypothesis**: Following a routine connection-pool and retry-backoff configuration release (`CHG-0042` on Day 33), subtle contention builds between `Card gateway` (`SVC-CARD-GW`) and `Processor adapter` (`SVC-PROC-ADP`), gradually degrading `Card authorization` (`SVC-CARD-AUTH`) under peak business hours without breaching any single-metric hard outage threshold.
3. **Operational / Security Mechanisms**:
   - Peak-hour thread/connection-pool saturation between `SVC-CARD-GW` and `SVC-PROC-ADP` amplifies retry storms.
   - Repeated retry framing triggers duplicate-token / soft-decline challenges in `Fraud Scoring Engine` (`SVC-FRAUD-ENG`) and `CTL-01`, creating lagging legitimate-card abandonment and merchant complaints (`customer_impact.csv`).
4. **Data Domains**:
   - Reference topology (`services.csv`, `controls.csv`, `risks.csv`, `relationships.csv`)
   - Service telemetry (`service_telemetry.csv`, hourly across 9 services)
   - Authorization aggregates (`authorization_aggregates.csv`, hourly across 16 channel/region segments)
   - Security & fraud alerts (`security_fraud_alerts.csv`, daily event stream)
   - Customer impact (`customer_impact.csv`, delayed 1–4 days)
   - Incidents (`incidents.csv`), Control tests (`control_tests.csv`), Known issues (`issues.csv`), Changes & releases (`changes_releases.csv`), Business events (`business_events.csv`).
5. **Plausible Temporal Progression (90 Days)**:
   - **Pre-Day 0**: 3–12 months of backlog issues, 3 quarters of passing control tests, 2 weeks of routine changes.
   - **Days 0–34 (Baseline)**: Realistic diurnal, weekday/weekend, and month-end traffic cycles with zero emerging risk.
   - **Days 35–64 (Emergence)**: Sub-threshold latency/error creep, soft-decline creep, recurring incidents, control failure, and security alerts—including a temporary cache-flush recovery (Days 48–50) and contradictory passing off-peak re-test (Day 50).
   - **Days 65–89 (Lagging Tail)**: Delayed merchant/customer complaints arrive (`observed_ts` 2–4 days after `event_ts`) while decoys subside.
6. **Alternative Explanations & Decoys**:
   - **Decoy 1**: Isolated severe batch-mount incident on `SVC-ACH-CLR` (Day 21, resolved cleanly).
   - **Decoy 2**: Legitimate promotional campaign (`BIZ-003`, `BIZ-004`, Days 41–43) lifting volume 1.75× on Mobile/Web without error-rate degradation.
   - **Decoy 3**: 12-hour telemetry collection gap & delayed backfill on `SVC-TREAS-RPT` (Day 52).
   - **Temporary Recovery / Contradiction**: Off-peak passing control re-test on Day 50 during partial pool-flush mitigation.

---

## 2. Concise CSV Data Dictionary

| File | Primary Key | Key Foreign Keys | Timestamps | Approx Rows | Description |
|---|---|---|---|---|---|
| `services.csv` | `service_id` | `primary_objective_id` | — | 10 | Digital payment applications & processes |
| `controls.csv` | `control_id` | `service_id` | — | 12 | Preventive, detective, and corrective controls |
| `risks.csv` | `risk_id` | — | — | 10 | Business objectives and risk taxonomy |
| `relationships.csv` | — | `source_id`, `target_id` | — | 42 | Typed topology (`serves`, `depends_on`, `supports_objective`, `monitors`, `mitigates`) |
| `service_telemetry.csv` | `telemetry_id` | `service_id` | `event_ts`, `observed_ts` | ~19,428 | Hourly latency (ms), error rate, CPU %, availability % |
| `authorization_aggregates.csv` | `agg_id` | `service_id` | `event_ts`, `observed_ts` | 34,560 | Hourly tx volume, soft-decline rate, timeout rate, avg auth ms |
| `security_fraud_alerts.csv` | `alert_id` | `service_id`, `control_id` | `event_ts`, `observed_ts` | ~2,150 | Individual security & fraud rule alerts (omitted in `hard`) |
| `customer_impact.csv` | `impact_id` | `service_id`, `objective_id` | `event_ts`, `observed_ts` | ~850 | Customer complaints & chargebacks (1–4 day observation lag) |
| `incidents.csv` | `incident_id` | `service_id`, `control_id` | `event_ts`, `observed_ts` | 21–28 | Operational incidents with severity, status, and duration |
| `changes_releases.csv` | `change_id` | `service_id` | `event_ts`, `observed_ts` | 81 | Config changes, patches, and releases (pre-Day-0 onward) |
| `control_tests.csv` | `test_id` | `control_id`, `service_id` | `event_ts`, `observed_ts` | 16 | Quarterly & ad-hoc control tests (`passed` / `failed`) |
| `issues.csv` | `issue_id` | `service_id`, `control_id` | `event_ts`, `observed_ts` | 18 | Known weaknesses opened 3–12 months pre-Day-0 onward |
| `business_events.csv` | `event_id` | `service_id` | `event_ts`, `observed_ts` | 6 | Marketing campaigns, month-end peaks, maintenance |
| `_eval_only/<ver>_eval.json` | — | — | — | 1/ver | Evaluation-only ground truth (never read as detection input) |

---

## 3. Cross-Version Evaluation Results (Frozen Thresholds from Version A)

| Version | Risk Present | Acceptable Window | Detected Day | Timing Error | False Emerging Alerts | Result |
|---|---|---|---|---|---|---|
| `main` (A) | Yes (`SVC-CARD-GW`) | `[39, 63]` | Day 47 | `0d` | `0` | **PASS** |
| `reseed` (B) | Yes (`SVC-CARD-GW`) | `[39, 63]` | Day 47 | `0d` | `0` | **PASS** |
| `shifted` (C) | Yes (`SVC-PROC-ADP`) | `[53, 77]` | Day 55 | `0d` | `0` | **PASS** |
| `null` (D) | No (decoys/noise only) | — | None | `0d` | `0` | **PASS** |
| `hard` (E) | Yes (dropped alerts, 0.68x) | `[39, 63]` | Day 47 | `0d` | `0` | **PASS** |
