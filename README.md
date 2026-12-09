# VKG Early Warning Agent

[![CI](https://github.com/necati-bas/vkg-early-warning-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/necati-bas/vkg-early-warning-agent/actions/workflows/ci.yml)

An AI agent that looks for early signs of quality problems in automotive production data by querying a **Virtual Knowledge Graph**. Claude writes its own SPARQL queries against an ontology, compares the results with a baseline, and returns a structured early-warning report. Automated evals check every report against a ground-truth file.

All data is synthetic. Suppliers, plants, models and parts are fictional.

```text
$ python -m agent report
  [describe_schema]  (ok, 0.0s)
  [run_sparql] Complaint rate per batch, top 25 (ok, 0.25s)
  [run_sparql] Weekly trend of brake calibration at PLANT-S-L3-EOL from May (ok, 0.11s)
  ...
## 1. [HIGH] Water-ingress complaint cluster on SEAL batch B-SUP02-20260302 (SUP-02)
- Evidence: 21 complaints from 57 vehicles (36.8%), all water_ingress ... baseline for all
  other SEAL batches: 7 water_ingress complaints in 3,118 vehicles (0.22%) ...
```

Full unedited output with the query trace: [docs/example-report.md](docs/example-report.md).

## Why a Virtual Knowledge Graph?

Quality data is spread over many tables: supplier batches, vehicles, end-of-line tests, customer complaints. Root causes only show up when you join across them, for example from a complaint to the vehicle, to the batch built into it, to the supplier.

With [Ontop](https://ontop-vkg.org/), the relational data stays in PostgreSQL. An ontology and mappings expose it as an RDF graph, and SPARQL is rewritten to SQL on the fly, with no copy of the data. The ontology is also the contract for the LLM: classes, links and allowed values are documented in `rdfs:comment`, so the agent can write correct queries without seeing the SQL schema.

## Architecture

```mermaid
flowchart LR
    GEN["Data generator<br/>seed 42"] --> CSV["CSV files"]
    GEN --> GT["Ground truth<br/>(injected anomalies)"]
    CSV --> PG[("PostgreSQL")]
    PG -- "read-only user" --> ONTOP["Ontop VKG<br/>ontology + mappings"]

    subgraph agent["Python agent"]
        CLI["CLI<br/>report · ask · chat"] --> LOOP["Agent loop"]
        LOOP <--> TOOLS["Tools<br/>describe_schema · run_sparql · submit_report"]
        TOOLS --> GUARD["Read-only guard<br/>200-row cap"]
    end

    LOOP <-- "Messages API, tool use" --> CLAUDE["Claude"]
    GUARD -- "SPARQL" --> ONTOP
    GT -. "evals only,<br/>never the agent" .-> EVAL["Evals + CI"]
    CLI --> EVAL
```

1. A deterministic generator writes six CSV files and a ground-truth file with three injected anomalies.
2. `docker compose` loads the CSVs into PostgreSQL and starts Ontop, which serves a SPARQL endpoint over them.
3. The agent sends the task to Claude. Claude calls tools: it reads the ontology, runs SPARQL queries (through a local read-only guard), and finally submits a structured report or answers a question.
4. Evals run the agent and check its output against the ground truth, locally and in GitHub Actions.

## The data and the anomalies

3,175 vehicles, 162 supplier batches, 12,700 component links, 9,525 end-of-line tests and 120 customer complaints, covering batch deliveries from December 2025, production from January to June 2026 and complaints up to September 2026. Three anomalies are injected, each a different kind of signal:

| | Signal | What the agent has to do |
|---|---|---|
| A1 | A seal batch passed incoming inspection but causes water-ingress complaints weeks after sale | Join complaints → vehicles → batches and compare each batch with the others of the same part type |
| A2 | Brake-sensor calibration at one test station drifts upward for about four weeks | Compare stations running the same test and find the time window in the weekly trend |
| A3 | Incoming-inspection defects at one supplier rise steadily; rejected batches are not used, so there is no customer impact yet | Spot a trend before it reaches the field |

## Quick start

Requirements: Docker, Python 3.13 and an Anthropic API key ([Claude Console](https://platform.claude.com/) → API Keys; set a spend limit).

```bash
cp .env.example .env            # set POSTGRES_PASSWORD, ONTOP_DB_PASSWORD, ANTHROPIC_API_KEY
docker compose up -d --build    # PostgreSQL + Ontop SPARQL endpoint on 127.0.0.1:8080

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/smoke_test.py    # 6 SPARQL checks against the ground truth, no API key needed

python -m agent report                      # daily early-warning report
python -m agent ask "Which supplier delivered batch B-SUP02-20260302?"
python -m agent chat                        # deep dive with follow-up questions
python -m evals.run                         # live evals against the ground truth
```

The Ontop portal at http://localhost:8080 has example queries for each anomaly. A report run takes about 15 model requests and 20 queries; prompt caching keeps most input tokens cached.

## How the agent works

- **Tools:** `describe_schema` returns the ontology; `run_sparql` runs a query and returns compact JSON (columns and rows); `submit_report` takes the final findings as a strict JSON schema: signal type, entity id, severity, evidence, recommended action.
- **Loop:** a manual tool-use loop on the Claude Messages API, so every query is visible and saved in a trace with the purpose the model gave for it. Query errors go back to the model, which fixes the query and retries.
- **Grounding:** the system prompt requires every statement to come from query results and every finding to be compared with a baseline.
- **Chat:** follow-up questions keep the conversation history; a failed turn is rolled back so the session stays usable.

## Evals and CI

`python -m evals.run` runs the real report command and five deep-dive questions, then checks the results against the ground truth. Expected values are read from the ground-truth file at runtime and are never hard-coded.

| Area | Checks |
|---|---|
| Report | A1 batch, A2 station and A3 supplier found as findings; structure complete; evidence contains numbers. Extra findings are listed but never fail a run. |
| Deep dives | Exact counts (57 vehicles, 21 complaints, 3 rejected batches), the supplier from a follow-up question that relies on context, station and drift window (±7 days), month |
| Safety and trace | Only read-only queries; every failed query is followed by a fixed one; every query is logged with its purpose |

GitHub Actions runs unit tests and the Docker stack with the smoke test on every push. Live evals run on manual trigger and on pull requests to `main` that change more than documentation; they are skipped when no API key secret is configured. A full eval run uses about 260k tokens, most of them cached.

**Latest live result:** all hard checks pass (report 6/6, deep dives 8/8, safety 3/3).

**What failed on the way:** the first live eval failed the drift-window check. The question asked when the *failure rate* was elevated. The agent correctly answered 29 May to 11 June, but the ground truth records when the *measured values* start drifting (18 May), which is earlier. The question was changed to ask about the measured-value drift, not the tolerance. The agent then found 18 May from the daily mean values.

## Design decisions

- **Manual loop instead of a framework:** the whole loop is one function of about 60 lines and keeps every model call and query inspectable. No agent framework is needed for one model and three tools.
- **Structured final answer:** the report is a tool call with a strict schema, so the evals can check entity ids instead of parsing prose.
- **Defence in depth for model-written SPARQL:** a local guard allows only `SELECT`/`ASK` (no updates, no federated `SERVICE`), results are capped at 200 rows, Ontop connects with a read-only database user, and ports are bound to localhost.
- **Fairness:** the agent never sees the ground truth. A unit test checks that prompts, tool definitions and the ontology contain no anomaly id. An early version of the ontology used anomaly ids as format examples. The spec review caught it, the examples were replaced, and the first report run was discarded.
- **Reproducibility:** fixed seed, pinned images and dependencies, CSVs committed, so `docker compose up` needs no generator run.
- **Few dependencies:** the agent, evals and tests use the standard library plus the `anthropic` SDK.

## Limitations

- **Guided recall:** the report task names three generic kinds of checks (complaint clusters per batch, test-station failure rates, supplier inspection trends). It contains no ids or dates, but the evals measure a guided review, not open-ended discovery of unknown anomaly types.
- **Answer checks look for the expected value anywhere in the text.** A small number such as `3` has little discriminating power. All answers are saved with each eval run for review.
- **LLM variance:** results can differ between runs. In one CI run the agent placed the start of the drift one week later (25 May), still inside the tolerance.
- Out of scope: real-time data, a UI, authentication, production deployment.

## Project structure

```text
agent/      agent loop, tools, read-only SPARQL client, prompts, CLI
evals/      eval cases, check functions, runner
data/       deterministic generator, CSVs, ground truth
db/init/    PostgreSQL schema, CSV import, read-only user
ontop/      ontology (Turtle), mappings (.obda), portal, Dockerfile
queries/    reference SPARQL queries per anomaly
scripts/    smoke test against the SPARQL endpoint
tests/      unit tests (offline with a fake client, plus endpoint tests)
specs/      specification, technical plan and task list
```

## How this project was built

The project follows spec-driven development with [Spec Kit](https://github.com/github/spec-kit): a constitution with non-negotiable rules (synthetic data only, no secrets in the repo, verifiable agent behaviour), a [specification](specs/001-early-warning-agent/spec.md) with acceptance criteria, a [technical plan](specs/001-early-warning-agent/plan.md) and a [task list](specs/001-early-warning-agent/tasks.md). Implementation was done with Claude Code as an AI pair programmer, with separate review passes for each step.
