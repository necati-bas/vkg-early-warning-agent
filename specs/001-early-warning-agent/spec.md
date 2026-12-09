# Spec 001: VKG Early Warning Agent

## Goal
Portfolio project: an AI early-warning agent that detects quality issues in (synthetic)
automotive data by querying a Virtual Knowledge Graph via SPARQL.

## User stories
- **US1 – Daily report:** As a quality engineer I get a daily list of anomalies
  (e.g. supplier batch linked to rising complaints, drifting test station, supplier with
  rising incoming-inspection rejects).
- **US2 – Deep dive:** I can ask follow-up questions in natural language
  ("Which vehicles contain batch X?", "Since when does station Y drift?") and get answers
  backed by SPARQL results.
- **US3 – Reviewer:** A recruiter/reviewer can start the project with Docker Compose,
  understand the architecture from the README and see evals passing in CI.

## Functional requirements
- FR1: Deterministic generator for suppliers, batches, production, tests, customer feedback
  with 2–3 injected anomalies and a ground-truth file.
- FR2: PostgreSQL loads the CSVs; Ontop exposes a SPARQL endpoint over them
  (ontology + mappings in repo).
- FR3: Python agent with LLM tool calling generates SPARQL, queries the endpoint,
  produces the daily report and answers deep dives.
- FR4: Evals with test questions and expected results, run in GitHub Actions.
- FR5: README with architecture diagram, quick start and design decisions.

## Acceptance criteria
- The agent's daily report finds all anomalies in the ground-truth file.
- `docker compose up` starts DB + SPARQL endpoint without manual steps.
- No secrets and no real company/part names in the repo.

## Out of scope
- Real-time streaming, UI frontend, authentication, production deployment.
