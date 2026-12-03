# Hackathon Challenge: Temporal Emergence of Enterprise Risk

## 1. Challenge Overview

Organizations receive thousands of operational, technology, security and custom signals every day. Most signals appear harmless when viewed individually. A small increase in response time, an isolated customer complaint or a delayed system alert may not justify immediate action.

Risk can nevertheless **emerge over time** when signals persist, accelerate, recur or begin to reinforce one another.

Your challenge is to build a prototype that identifies such patterns early enough to support investigation and action.

> **Core question:** Can a system recognize when disconnected events are becoming a meaningful enterprise risk, without treating every unusual event as a crisis?

No real organizational data is provided. Teams must research the domain, make reasonable assumptions, and generate synthetic data suitable for demonstrating their approach.

---

## 2. Scenario

A fictional enterprise operates several digital services, including a customer payment platform. Over a period of time, the organization observes a mixture of:

- changes in transaction volumes and application performance;
- operational incidents;
- known technology or process weaknesses;
- monitoring and control results;
- customer-impact indicators;
- cyber-security and fraud-related alerts;
- changes, releases and business events.

Some signals may be related. Others may be normal variation, incomplete records, delayed observations or unrelated noise.

The organization wants to know whether a material risk is beginning to emerge, what evidence supports that conclusion and when the evidence became significant enough to warrant investigation.

---

## 3. Essential Domain Context

### Enterprise risk

An enterprise risk is a condition or event that could prevent an organization from achieving an important objective. In this scenario, relevant objectives might include:

- completing legitimate payments reliably;
- protecting customer accounts;
- preventing fraudulent transactions;
- maintaining service availability;
- detecting operational problems promptly.

### Risk signal

A risk signal is an observation that may indicate a change in exposure. It is evidence, not a conclusion. Examples include a performance metric, an incident, a customer-impact measure, a control result or a known issue.

### Control

A control is a safeguard intended to prevent, detect or reduce a risk. Examples include transaction monitoring, automatic capacity scaling, fraud rules, access controls or operational alerts.

### Incident and issue

An **incident** is an event that has affected or could immediately affect a service. An **issue** is a known weakness that requires correction. Either may contribute to an emerging pattern, but neither automatically proves that an enterprise risk is emerging.

### Temporal Emergence

Temporal emergence occurs when the **sequence and combination** of observations becomes more meaningful than the individual observations.

Potential characteristics include persistence, increasing frequency, acceleration, severity escalation, related control weakness, cross-system correlation and growing business impact. Teams should research these concepts and decide which are relevant to their design.

---

## 4. Synthetic Data Expectations

Teams must create their own synthetic dataset. A useful dataset will normally contain several connected domains, but the exact files and schemas are left to the team.

Possible domains include:

| Data domain | Possible contents |
|---|---|
| Business and application context | Services, applications, criticality, dependencies, business purpose |
| Risk taxonomy | Risks, descriptions, causes, consequences or failure modes |
| Operational telemetry | Availability, latency, transaction success, capacity, errors or throughput |
| Security or fraud signals | Login anomalies, blocked activity, fraud alerts, device or transaction patterns |
| Incidents | Disruptions, severity, affected service, duration and impact | 
| Controls | Safeguards, expected behavior, test results, effectiveness or failures |
| Issues | Known weaknesses, remediation status, age and severity |
| Business or technology events | Campaigns, releases, configuration changes, vendor events or demand changes |
| Customer-impact indicators | Complaints, failed transactions, abandonment, refunds or support contacts |
| Relationships | Links among applications, controls, risks, incidents and dependencies |

Teams do not need to use every domain. They should select enough data to make temporal emergence detectable but not trivial.

### Minimum data qualities

The synthetic data should include:

- a meaningful time dimension;
- a period representing normal or expected operation;
- weak or ambiguous signals;
- at least one pattern that develops across multiple observations;
- unrelated noise or plausible false leads;
- incomplete, delayed or contradictory evidence;
- stable identifiers connecting related records;
- a documented expected outcome for evaluation.

Synthetic data must not contain real customer, account, card, employee, credential or organization information.

---

## 5. Synthetic Data Generation Prompt

The following prompt is a starting point. Teams should modify it based on their research and chosen hypothesis rather than use it unchanged.

```text
Act as a synthetic-data designer for a hackathon.

Create a fictional enterprise scenario in the digital payments, cyber-security, fraud or technology-resilience domain. The scenario must demonstrate temporal emergence: individual signals should initially be weak or ambiguous, but a meaningful enterprise risk should become visible when evidence is connected across time and data domains.

First propose:
1. the business objective at risk;
2. the emerging-risk hypothesis;
3. the operational or security mechanisms that could cause it;
4. the data domains needed to observe it;
5. a plausible temporal progression from normal operation to growing concern;
6. alternative explanations that create ambiguity.

Then propose a set of CSV files and schemas. Include stable identifiers and timestamps so that records can be joined.
Use only fictional data.

The generated dataset must include:
- a normal baseline;
- gradual or recurring weak signals;
- evidence from multiple data domains;
- irrelevant noise and isolated anomalies;
- at least one temporary recovery;
- at least one contradiction or alternative explanation;
- at least one missing or delayed observation;
- one genuine emerging-risk pattern;
- one pattern that should not be classified as an emerging risk.

Do not make the answer obvious through labels such as EMERGING_RISK, PRE_OUTAGE or ROOT_CAUSE.
Do not place the correct conclusion in the analytical input files.

Create a separate evaluation-only file containing the intended scenario, reasonable detection window, supporting evidence categories
and expected non-alert cases. This file must not be used by the detection system.

Before producing data, explain the assumptions and verify that the sequence is plausible. Produce each CSV separately and provide a concise data dictionary.
```

---

## 6. Data Review Prompt

Teams may use the following prompt to review their generated data without asking the model to solve the challenge:

```text
Review the supplied synthetic datasets for structural and scenario quality.

Check:
1. primary-key uniqueness and foreign-key consistency;
2. valid timestamps and causal ordering;
3. consistent units and category values;
4. whether a normal baseline exists;
5. whether the emerging pattern develops over time rather than appearing immediately;
6. whether multiple data domains provide independent evidence;
7. whether noise, contradictions, missing information and non-alert cases exist;
8. whether labels or descriptions accidentally reveal the expected answer;
9. whether a simple single-threshold rule could solve the scenario too easily;
10. whether any personal or real organizational data is present.

Return problems and recommended corrections. Do not infer or reveal the intended risk conclusion unless it is explicitly present in the evaluation-only file.
```

---

## 7. Closing Thought

The objective is not merely to find unusual data.

> The objective is to determine when scattered and imperfect signals become sufficient evidence of a developing risk, while preserving room for doubt, investigation and human judgement.


