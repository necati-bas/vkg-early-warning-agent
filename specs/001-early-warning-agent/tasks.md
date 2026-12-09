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
- [ ] T3.1 Choose LLM provider, `.env.example`, config
- [ ] T3.2 Tools: run_sparql, describe_schema
- [ ] T3.3 Daily report mode
- [ ] T3.4 Deep-dive (chat) mode

## Step 4 – Evals + CI (FR4)
- [ ] T4.1 Eval set (questions + expected results from ground truth)
- [ ] T4.2 Eval runner
- [ ] T4.3 GitHub Actions workflow

## Step 5 – Documentation (FR5)
- [ ] T5.1 README: architecture diagram, quick start, design decisions
