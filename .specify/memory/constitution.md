# VKG Early Warning Agent Constitution

## Core Principles

### I. Synthetic Data Only (NON-NEGOTIABLE)
All data is generated synthetically. No real company, supplier, plant, product or part names,
no part numbers, no data or wording taken from any employer. Names are clearly fictional
(e.g. "Supplier Alpha", "Plant South", model "Aurora").

### II. Secrets Stay Local
API keys and credentials live only in `.env`, which is listed in `.gitignore`. The repo ships
`.env.example` with empty values. No secrets in code, logs, test fixtures or CI config
(CI uses GitHub Actions secrets).

### III. Reproducible by Default
Data generation is deterministic (fixed seed). `docker compose up` plus one command must be
enough to run the full stack locally. Injected anomalies are documented in a ground-truth file
so agent results can be checked automatically.

### IV. Verifiable Agent Behaviour
Every agent capability (daily anomaly report, deep-dive answers) is covered by evals with
expected results. Evals run in GitHub Actions. Results are reported honestly, including failures.

### V. Simplicity and Explainability
Prefer the standard library and few, well-known dependencies. Every design decision that is not
obvious is written down (README "Design decisions" and PROGRESS.json `decisions`).

## Technology Constraints
- PostgreSQL as relational source, Ontop as Virtual Knowledge Graph (SPARQL over SQL via
  ontology + R2RML/OBDA mappings), Python agent with LLM tool calling.
- Ontology and mappings are versioned in the repo.

## Development Workflow
- Work proceeds step by step; each step is explained briefly and needs the owner's OK before
  the next one starts.
- Tasks are tracked in `specs/<feature>/tasks.md`; PROGRESS.json tracks decisions, open
  questions and session log.

## Governance
This constitution takes precedence over other conventions in this repo. Changes are made
explicitly, with version bump and date.

**Version**: 1.0.0 | **Ratified**: 2026-12-09 | **Last Amended**: 2026-12-09
