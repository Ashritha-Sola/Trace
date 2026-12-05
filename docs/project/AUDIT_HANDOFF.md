# Handoff (2026-12-06, ~05:15 IST)

**State:** stable and submission-ready.
- 72/72 pytest offline, including the 90K test.
- 18/18 Node UI tests.
- Organiser self-check all ✅ except the demo link.
- Results are in `TEST_RESULTS.md`; status is in `MASTER_CHECKLIST.md`.

**How to verify** (Windows: use Docker, because local pandas is blocked by Application Control):
- `docker build -t trace .`
- Tests: `docker run --rm --network=none trace python -m pytest -q`
- Self-check: `bash .github/scripts/self-check.sh` (Git Bash: prefix `MSYS_NO_PATHCONV=1`).

**Run for judges:**
- `docker run -p 8080:8080 --env-file .env.example trace`, then open `http://localhost:8080`. The first account created becomes the admin.
- Use `-e TRACE_AUTH_ENABLED=false` only for local demos without sign-in.

**Added this session:**
- `code/src/generate_dataset_cli.py`: the team's script. Changes: reusable `run()` / `build_parser()`, seed-derived scenario parameters, and in-app exports under `data/generated/_exports`.
- API:
  - `POST /api/datasets/generate`
  - `GET /api/datasets/generated/{name}/download?format=zip|csv`
  - `GET /api/eval/compare` (cached)
- `eval_harness.compare_methods`, `ablation_configs`, `labelled_versions`.
- UI:
  - Data Explorer generate card and result panel.
  - Evaluation Lab "Baselines and ablations" panel.
  - Overview first-run page.
- Data: `code/src/data/holdout/` (3 versions plus `_eval_only`). `data/generated/` and `generated_datasets/` are git-ignored.
- Tests: `code/test/test_generation_and_comparison.py` (6 tests).

**Next (needs approval):**
1. A new risk-family mechanism in `generate_datasets.py`, with its own held-out sets.
2. Rate limiting.
3. Lifecycle retention.
