# Tasks: 001 VKG Early Warning Agent

Each step needs the owner's OK before the next one starts.

## Step 1 – Synthetic data (FR1)
- [x] T1.1 `data/generate_data.py`: suppliers, batches, vehicles, components, tests, feedback
- [x] T1.2 Inject anomalies A1–A3 and write `data/csv/anomalies_ground_truth.json`
- [x] T1.3 Run generator, verify anomalies are visible in the data (deterministic, verified)

## Step 2 – Virtual Knowledge Graph (FR2)
- [x] T2.1 Docker Compose: PostgreSQL with schema + CSV import (read-only user for Ontop)
- [x] T2.2 Ontology (OWL/Turtle) for supplier, batch, vehicle, test, feedback
- [x] T2.3 Ontop mappings + SPARQL endpoint service (+ portal with example queries)
- [x] T2.4 Smoke-test SPARQL queries for each anomaly — 6/6 passed against the real Docker stack (Postgres + Ontop)

## Step 3 – Agent (FR3)
- [x] T3.1 Choose LLM provider, `.env.example`, config — Claude Messages API (anthropic 2.18.0), `agent/config.py`
- [x] T3.2 Tools: run_sparql, describe_schema (+ submit_report) — read-only guard, 200-row cap; 27 unit tests pass incl. leakage check
- [x] T3.3 Daily report mode — `python -m agent report`; live run found A1, A2, A3 (15 requests, 22 queries, 0 query errors)
- [x] T3.4 Deep-dive mode — `ask` / `chat`; live answer verified against CSVs (SUP-03 281, SUP-04 269 vehicles in June)

## Step 4 – Evals + CI (FR4)
- [x] T4.1 Eval set (questions + expected results from ground truth) — `evals/cases.json`
- [x] T4.2 Eval runner — `python -m evals.run`; live: report 6/6 hard checks, deep dives 8/8 hard checks (after AC-D4 fix)
- [ ] T4.3 GitHub Actions workflow — written; pending first green run on GitHub (needs secret ANTHROPIC_API_KEY for evals job)

Sub-tasks (from [plan.md](plan.md) sections 8–9):
- [x] T4.1a [P] `evals/cases.json`: deep-dive questions AC-D1–D5 mapped to ground-truth fields (no hard-coded expected values) — depends on T4.1
- [x] T4.2a [P] `evals/checks.py` + `tests/test_evals.py`: pure check functions (entity-id match, number/rate/date tolerance, trace checks AC-T1/T3/T4), offline unit tests with phrasing variants
- [x] T4.2b `evals/run.py`: report via `python -m agent report --json`, deep dives in-process (AC-D2→D3 one session), results JSON + Markdown summary, token budget `EVAL_MAX_TOKENS` — depends on T4.1a, T4.2a
- [x] T4.2c AC-T6 static check of prompts, tool schemas and ontology (offline) — done early as `tests/test_no_leakage.py`
- [x] T4.3a `.github/workflows/ci.yml`: jobs `unit` and `stack` (random `.env` passwords, compose up, smoke test, endpoint tests) — depends on T4.2c
- [x] T4.3b `ci.yml` job `evals` with `secrets.ANTHROPIC_API_KEY`, artifact upload, step summary; trigger: workflow_dispatch + PRs to main, 1 run (Q9 decided) — depends on T4.2b, T4.3a, Q9

## Step 5 – Documentation (FR5)
- [x] T5.1 README: architecture diagram, quick start, design decisions — `README.md`, example output in `docs/example-report.md`
