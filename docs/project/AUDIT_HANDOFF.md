# Audit handoff (resume here)

- **Scope:** only `Trace/`. Ignore `codex/`, `wfhackathon/` and the outer `codeiton26-uc04-t20/` copy (it is an older tree of the same repo). No Git operations: the user commits and pushes.
- **Full findings:** [`MASTER_CHECKLIST.md`](MASTER_CHECKLIST.md). Issue IDs `ISS-xx`; submission items `SUB-xx`.

## How to verify (works on this Windows machine)
- **Local Python will not work.** Windows Application Control blocks pandas DLLs in temp venvs, and no system Python has the dependencies. **Use Docker:**
  - `docker build -t trace-audit .` (from `Trace/`)
  - `MSYS_NO_PATHCONV=1 docker run --rm --network=none trace-audit python -m pytest -q` → 30 passed, 1 deselected
  - `… -o addopts="" -k 90k` → 63 s, FAILED
  - `MSYS_NO_PATHCONV=1 docker run --rm --network=none -w /app/src trace-audit python evaluate.py --versions data/datasets` → 5/5 PASS (detect 47/47/55/–/47)
- **App:** `docker run -d -p 127.0.0.1:8099:8080 trace-audit`. Mount `code/src/frontend` read-only over `/app/src/frontend` to test UI edits without rebuilding.
- **Frontend tests:** `cd code && node --test "test/frontend/*.test.mjs"` → 18 pass.
- **Playwright:** available in `C:/Users/solaa/Hackathon/codeiton26-uc04-t20/.venv/Scripts/python.exe` (Chromium ok).

## Key engine facts (avoid re-reading)
- **Pipeline:** `challenge_adapter.load_challenge_folder` turns the raw CSVs (~57K rows) into ~350 signal records (KRI z-scores vs days ≤33 baseline, bursts, discrete events). `ReplayEngine.step_day` then runs `KnowledgeGraph.ingest_day` (entity-bucketed HYBRID_LINK) → `TemporalEngine.evaluate_day` (weighted score − penalties → emerging/ambiguous/unknown_pattern/none) → narrator → audit.
- **Identity:**
  - Insight id = `INS-D{day}-{cluster_id}`.
  - cluster_id = `CLU-{first entity}`, or positional `NOVEL-n` / `NOISE-n`.
  - hypothesis_id lineage is assigned by evidence overlap with the previous day.
- **Reviews:** in-memory only, two clocks (`assessment_day`, `clock_day`).
- **Detection timing:** main/reseed/hard detect on Day 47 only because the contradiction gate clears when routine passing test CTLT-0009 leaves the 7-day window (ISS-05).

## Next step
Waiting for user authorization of the next checklist item. The recommended order is in MASTER_CHECKLIST §10.

---

## Update: implementation phase complete (2026-12-06 ~03:40 IST)

All ISS items are resolved, partially resolved with a documented limitation, or deferred as optional. See **MASTER_CHECKLIST.md §11** for the per-issue root cause, fix and test.

**Results:**
- 49/49 pytest, including the 90K test (24.9 s).
- 18/18 Node UI tests.
- Organiser self-check all ✅ except the demo link.
- A–E: 5/5 PASS with 0 false emerging alerts. Detection moved from Day 47 to Day 41 for main, reseed and hard.

The Expected Outcomes test results are in **TEST_RESULTS.md**.

**Still for the team:**
- Deck `docs/CodeItOn_LT_Demo_UC04_Team20_2026.pptx`.
- Demo link in `artifacts/demo/DEMO.md`.
- Team roles in the README.
- Confirm the pushed repo root is `Trace/`'s contents.
- All git operations.
