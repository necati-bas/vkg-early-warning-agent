# Plan 001: VKG Early Warning Agent

Spec: [`spec.md`](spec.md) · Tasks: [`tasks.md`](tasks.md) · Principles:
[`constitution.md`](../../.specify/memory/constitution.md)

Steps 1–3 are built; this plan records the **as-built design** so a reviewer can trace
spec → plan → code. Steps 4 (evals + CI) and 5 (README) are **planned** (sections 8–10).

---

## 1. Architecture

```mermaid
flowchart LR
    subgraph build["Offline, once (deterministic)"]
        GEN["data/generate_data.py<br/>seed 42"] --> CSV["data/csv/*.csv<br/>(committed)"]
        GEN --> GT["anomalies_ground_truth.json"]
    end

    subgraph stack["docker compose (ports bound to 127.0.0.1)"]
        PG[("PostgreSQL 17<br/>db/init/*")]
        ONTOP["Ontop 5.5 VKG<br/>ontology.ttl + mapping.obda"]
        PG -- "JDBC, read-only user<br/>ontop_reader" --> ONTOP
    end

    CSV -- "COPY at first start" --> PG

    subgraph agent["Python agent (agent/)"]
        CLI["CLI<br/>report | ask | chat"] --> LOOP["Agent loop<br/>agent.py"]
        LOOP <--> TOOLS["tools.py<br/>describe_schema · run_sparql · submit_report"]
        TOOLS --> GUARD["sparql.py<br/>read-only guard, 200-row cap"]
    end

    LOOP <-- "Messages API<br/>tool use" --> CLAUDE["Claude<br/>(claude-opus-5-5)"]
    GUARD -- "SPARQL SELECT/ASK<br/>HTTP :8080/sparql" --> ONTOP
    TOOLS -. "reads" .-> ONTO["ontop/input/ontology.ttl"]
    CLI --> OUT["Markdown report / answers<br/>+ trace + token usage (JSON)"]

    GT -. "only evals / smoke test read this,<br/>never the agent" .-> EVAL["scripts/smoke_test.py<br/>evals/ (Step 4)"]
    OUT -.-> EVAL
```

Data flow: the generator writes CSVs and a ground-truth file → PostgreSQL loads the CSVs →
Ontop exposes them as a virtual RDF graph (no materialisation; SPARQL is rewritten to SQL) →
the agent asks Claude, which calls tools; `run_sparql` sends model-written queries through a
local guard to Ontop → the run ends with a structured report (`submit_report`) or a text
answer, plus a trace of every tool call.

## 2. Components

| Component | Files | Role |
|-----------|-------|------|
| Data generator | `data/generate_data.py` | Stdlib only, seed 42. 6 suppliers, 162 batches, 3,175 vehicles, 12,700 component links, 9,525 EOL tests, 120 complaints. Injects A1–A3, writes `anomalies_ground_truth.json`. |
| Relational source | `db/init/01_schema.sql`, `02_load.sql`, `03_readonly_user.sh` | Schema with PK/FK (helps Ontop optimise), CSV `COPY`, read-only role `ontop_reader`. |
| VKG | `ontop/Dockerfile`, `ontop/input/ontology.ttl`, `mapping.obda`, `ontop.properties`, `portal.toml` | Ontop 5.5.0 + PostgreSQL JDBC 42.7.15. Native `.obda` mappings. Portal with example queries. |
| Stack | `docker-compose.yml`, `.env.example` | Postgres healthcheck gates Ontop start; passwords from `.env` (`:?` fails fast if missing). |
| Smoke test | `scripts/smoke_test.py`, `queries/*.rq` | Waits for the endpoint, runs 4 fixed queries, checks 6 values against the ground truth. |
| Config | `agent/config.py` | Minimal `.env` loader (env wins over file, empty values skipped); `Settings` (endpoint, model, effort, max turns). |
| SPARQL client | `agent/sparql.py` | Read-only guard, HTTP POST, error mapping to `QueryError`, compact JSON result, row cap. |
| Tools | `agent/tools.py` | Tool schemas (`strict: true`) and `execute()` dispatcher. |
| Prompts | `agent/prompts.py` | System prompt (working rules) and daily report task (generic checks only). |
| Agent loop | `agent/agent.py` | Manual tool-use loop on `client.beta.messages.create`; trace, usage, termination rules. |
| CLI | `agent/__main__.py` | `python -m agent report [--json FILE]`, `ask "<q>"`, `chat`; maps API errors to exit code 1. |
| Unit tests | `tests/test_agent.py`, `test_sparql.py`, `test_config.py` | 25 stdlib `unittest` tests; endpoint tests auto-skip if the stack is down. |

## 3. Data model and ontology

Namespace `https://example.org/ew#`. Six classes, each backed by one table:

```
Supplier <-suppliedBy- SupplierBatch <-containsBatch- Vehicle <-testedVehicle- TestResult -atStation-> TestStation
                                                         ^
                                                         └-aboutVehicle- CustomerFeedback
```

- `TestStation` has no table of its own; it is derived from `SELECT DISTINCT station_id FROM test_results`.
- `vehicle_components` (vehicle, part type, batch) becomes the `containsBatch` link — the join
  that lets complaints be traced back to a supplier batch (A1).
- Optional spec limits (`lowerLimit`, `upperLimit`) are separate mappings so absent values
  produce no triples instead of nulls.
- Every class and property has an `rdfs:comment` with allowed values or an id format. The agent
  reads this file via `describe_schema` (FR3.1), so the comments are part of the agent contract.
- Example ids in comments are non-anomalous (`SUP-05`, `B-SUP05-20260105`, `PLANT-N-L1-EOL`).
  The earlier examples pointed at A1/A2 entities; this leak (Q7) is **resolved**.

Injected anomalies (ground truth): **A1** seal batch `B-SUP02-20260302` → 21/57 vehicles with
water-ingress complaints (36.8 % vs 0.2 %); **A2** `PLANT-S-L3-EOL` brake-sensor calibration
drift 2026-05-18 … 2026-06-12 (15.2 % vs 0.03 % fail rate); **A3** `SUP-04` rising
incoming-inspection defects, 3 rejected batches in 2026-06, no customer impact.

## 4. Agent design

### 4.1 Tools and contracts

| Tool | Input | Output (`tool_result`) | Errors |
|------|-------|------------------------|--------|
| `describe_schema` | `{}` | Full `ontology.ttl` text | — |
| `run_sparql` | `query` (full SPARQL incl. PREFIX), `purpose` (one sentence) — both required | SELECT: `{"columns","rows","row_count","truncated"}`; ASK: `{"boolean"}`; compact JSON | Guard rejection, HTTP status + body (≤ 2,000 chars), unreachable endpoint, non-JSON body, unexpected format → `is_error: true` with message |
| `submit_report` (report mode only) | `summary`, `findings[]` with `signal_type` (enum: `batch_complaint_cluster`, `test_station_anomaly`, `incoming_inspection_trend`, `other`), `entity_id`, `title`, `severity` (high/medium/low), `evidence`, `recommended_action` — all required | `"Report received."` | — |

All schemas use `strict: true` and `additionalProperties: false`, so the API guarantees the
input shape (AC-R4 field completeness). Unknown tool names and bad inputs return an error
result instead of raising.

### 4.2 Loop (`Agent._run`)

1. Call `client.beta.messages.create(model, system=SYSTEM, tools, messages, output_config={"effort"}, cache_control, betas=[server-side-fallback], fallbacks="default")`.
2. Append the **full** assistant content (thinking and fallback blocks included) to history.
3. `stop_reason == "refusal"` → `AgentError` with the refusal category. `max_tokens` → `AgentError`.
4. No `tool_use` blocks → done (text answer). In report mode the model is **nudged once**
   ("Call submit_report now …"); a second stop without a report returns `report=None`, which
   the CLI turns into an error and exit code 1 (FR3.2 "fails visibly").
5. Otherwise run every tool call of the turn, record a `ToolCall` (name, input, is_error,
   300-char preview, seconds) in the trace, and send **all** results back in one user message.
6. A successful `submit_report` ends the run (other tool calls in the same turn are still answered).
7. After `max_turns` (default 30) iterations → `AgentError("No final answer after N model turns.")`.

### 4.3 Modes and history

- **Report** (`daily_report`): fresh message list, `REPORT_TOOLS`, `require_report=True`.
- **Deep dive** (`ask`): shares `self.messages` across calls, so follow-ups keep context
  (`chat` and AC-D3). **History rollback:** on any exception the messages appended since the
  checkpoint are deleted, so a failed question never leaves an unanswered `tool_use` that would
  make the next request invalid. The `chat` loop catches `AgentError`/`APIError` per question
  and keeps the session alive (FR3.7).

### 4.4 Safety and cost controls

- **Read-only guard** (`check_read_only`): strings, IRIs, comments, variables and prefixed names
  are masked first, then the query is rejected if it contains `INSERT|DELETE|LOAD|CLEAR|DROP|
  CREATE|ADD|MOVE|COPY|WITH|SERVICE` or its form is not `SELECT`/`ASK` (CONSTRUCT and DESCRIBE
  are rejected too). Runs before any network call. Second line of defence behind `ontop_reader`.
- **Row cap:** at most 200 rows go back to the model; `row_count` and `truncated` tell it more
  exist. HTTP timeout 60 s.
- **Turn limit** per run / per question (`AGENT_MAX_TURNS`), `MAX_TOKENS = 16000` per response.
- **Prompt caching:** top-level `cache_control: ephemeral` caches system + tools + history
  prefix, so the ontology and earlier turns are read from cache in later turns. Usage (incl.
  cache read/write tokens) is summed per run and printed.
- **Refusal fallback:** beta `server-side-fallback-2026-07-01` with `fallbacks="default"`
  re-runs a refused request on a fallback model server-side; a refusal that still reaches the
  client ends the run with a clear error.
- **Effort:** `high` by default (`AGENT_EFFORT`), adaptive thinking (default, cannot be
  disabled on this model). SPARQL over an unfamiliar ontology benefits from deeper reasoning.
- **Fairness (FR3.9):** prompts name only generic checks; the ground-truth file is not mounted
  into Ontop, not in the ontology and not reachable through any tool.

## 5. Key decisions

Full log with dates: `PROGRESS.json` → `decisions`. Constitution principles in brackets.

| Decision | Rationale |
|----------|-----------|
| Synthetic, fictional names only ("Supplier Alpha", "Aurora") | [I] No employer data or real names. |
| Generator stdlib-only, seed 42, CSVs committed | [III] Reproducible; `docker compose up` works without running Python. |
| Six tables incl. `vehicle_components` link table | Needed to trace complaints to a batch — the core value of a knowledge graph. |
| Three anomaly types (cross-table root cause, time-series drift, early trend) | Exercises different query patterns; A3 has no customer impact, so only inspection data reveals it. |
| Pinned images `postgres:17.12-alpine`, `ontop/ontop:5.5.0`, JDBC 42.7.15, `anthropic==2.18.0` | [III] NFR3. |
| Native `.obda` mappings, not R2RML | [V] Shorter and readable for reviewers. |
| Read-only DB user + local SPARQL guard | [II]/[IV] Defence in depth for model-written queries (FR3.5). |
| Ports bound to `127.0.0.1`, secrets only in `.env` / CI secrets | [II] NFR1. |
| Claude Messages API with a **manual** tool loop (no beta tool runner, no managed agents) | [IV]/[V] Every call is traced for CLI and evals; loop is small and explainable. |
| Report as a strict `submit_report` tool call | [IV] Machine-checkable against ground truth; `tool_choice` cannot force a call on this model, hence one nudge. |
| Neutral signal-type names, generic prompts, non-anomalous ontology examples | [IV] Evals must show the agent finds anomalies itself (FR3.9, AC-T6). |
| Only `anthropic` as dependency; tests with stdlib `unittest` | [V] NFR4. |

## 6. Traceability

| Requirement | Component (file) | Verified by |
|-------------|------------------|-------------|
| FR1 | `data/generate_data.py` | `scripts/smoke_test.py` (6 checks vs ground truth) |
| FR2, AC-S1 | `docker-compose.yml`, `db/init/*`, `ontop/*` | Smoke test; `tests/test_sparql.py::AgainstEndpoint`; CI stack job (T4.3) |
| AC-S2, NFR1 | `.gitignore`, `.env.example`, `config.load_dotenv` | `tests/test_config.py`; secret scan in CI (proposed T4.3b) |
| FR3.1 | `prompts.SYSTEM`, `tools.DESCRIBE_SCHEMA` | `test_describe_schema`; eval check "first `run_sparql` after `describe_schema`" (T4.2a) |
| FR3.2, AC-R1–R5 | `Agent.daily_report`, `tools.SUBMIT_REPORT`, `__main__.render_report` | `test_report_*` (offline); live report eval (T4.2b) |
| FR3.3, AC-D1–D5 | `Agent.ask`, `chat` command | `test_follow_up_keeps_history`, rollback tests; live deep-dive eval (T4.2b) |
| FR3.4 | `prompts.SYSTEM` | Live evals (numbers must match ground truth) |
| FR3.5, AC-T1 | `sparql.check_read_only` | `ReadOnlyGuard` tests; trace scan in evals (T4.2a) |
| FR3.6, AC-T2 | `sparql.run_query` (`MAX_ROWS`) | `test_large_result_is_truncated` |
| FR3.7, AC-T3 | `tools.execute`, `chat` error handling | `test_tool_error_is_passed_to_the_model`, `test_bad_query_returns_endpoint_error_to_model`; trace check in evals |
| FR3.8, AC-T4 | `ToolCall` trace, `report --json` | `test_tool_round_trip_then_answer`; trace check in evals |
| FR3.9, AC-T6 | `prompts.py`, `tools.py`, `ontology.ttl` | Static fairness test (proposed T4.2c) |
| NFR2, AC-T5 | `Settings.max_turns`, `Agent._run` | `test_turn_limit`, `test_max_tokens_raises` |
| NFR3 | Pinned versions, seed, committed CSVs | CI from a clean checkout (T4.3) |
| NFR4 | `requirements.txt` | Review |
| FR4 | `evals/` (planned) | `.github/workflows/ci.yml` (planned) |
| FR5 | `README.md` (planned) | Review |

## 7. Testing strategy

| Layer | What | Needs | When |
|-------|------|-------|------|
| Unit, offline | Loop logic with a scripted `FakeClient` (tool round trip, parallel results, nudge, refusal, rollback, turn limit, max_tokens, tool errors); guard; error mapping; `.env` parsing | Python only | Every push |
| Endpoint | Real Ontop: counts, truncation, endpoint error passthrough, schema tool | `docker compose up` | Every push (CI stack job) |
| Smoke | Fixed SPARQL per anomaly vs ground truth — proves the anomalies are queryable, independent of the LLM | Stack | Every push |
| Live evals | Real model: report vs AC-R, deep dives vs AC-D, trace vs AC-T | Stack + `ANTHROPIC_API_KEY` | See Q9 |

Command today: `python -m unittest discover -s tests -v` (25 tests).

## 8. Step 4 plan: evals

New package `evals/` (stdlib only), so evals stay separate from the agent and never ship
the ground truth into it.

**Expected values are derived from `data/csv/anomalies_ground_truth.json` at runtime**, not
hard-coded, so regenerating data cannot silently desync the evals. The question set
(`evals/cases.json`) holds only questions and which ground-truth fields they map to.

**Runner** (`python -m evals.run [--repeats N] [--out evals/results/]`):

1. Report: run `python -m agent report --json <tmp>` as a subprocess (tests the real CLI path,
   exit code included). Non-zero exit or missing JSON → AC-R4 fails.
2. Deep dives: in-process via `Agent(Settings.from_env())` — AC-D1, AC-D2→AC-D3 in **one**
   session (context retention), AC-D4, AC-D5 each in a fresh agent. In-process because `ask`
   has no `--json` and AC-D3 needs a shared session.
3. Apply checks, write `results/<timestamp>.json` (report, answers, traces, usage, verdicts) and
   a Markdown summary to stdout and `$GITHUB_STEP_SUMMARY` when set. Exit 1 if a hard check fails.

**Checks** (`evals/checks.py`, pure functions, unit-tested offline):

| Check | Rule |
|-------|------|
| AC-R1–R3 | A finding whose `entity_id.strip().lower()` equals the ground-truth id. |
| AC-R4 | Exactly one report; every finding has six non-empty fields. |
| AC-R5 | Each `evidence` contains a digit-based number. |
| Extra findings | Listed and counted (precision metric). Pass/fail per Q8. |
| AC-D1/D2/D5 | Answer contains the expected id(s) and integer as a standalone number; rates ±1 pp; D5 month as `2026-06` or "June 2026". |
| AC-D3 | Answer contains `SUP-02` or "Supplier Beta". |
| AC-D4 | `PLANT-S-L3-EOL` plus a start and end date within ±7 days; parser accepts ISO dates and "May 18[, 2026]" / "18 May 2026". |
| AC-T1 | No trace query matches the guard's forbidden set (re-use `check_read_only`). |
| AC-T3 | Every failed `run_sparql` is followed by a later successful one (only evaluated if an error occurred). |
| AC-T4 | Every `run_sparql` trace entry has non-empty `query` and `purpose`. |
| AC-T6 | Static: `SYSTEM`, `DAILY_REPORT_TASK`, all tool schemas and `ontology.ttl` contain no ground-truth id or type name (offline unit test, runs every push). |
| FR3.1 | Informational: `describe_schema` precedes the first `run_sparql`. |

AC-T2 and AC-T5 stay offline/endpoint tests (deterministic; no live model needed).
Severity is not checked (no ground truth).

**Cost guard:** runner sums token usage across cases and aborts remaining cases once
`EVAL_MAX_TOKENS` (env, default proposed 2M input+output) is exceeded; turn limit still applies
per run.

## 9. Step 4 plan: GitHub Actions (`.github/workflows/ci.yml`)

| Job | Trigger | Steps |
|-----|---------|-------|
| `unit` | push, pull_request | checkout → setup-python 3.13 → `pip install -r requirements.txt` → unittest (endpoint tests skip) |
| `stack` | push, pull_request | write `.env` with random passwords (`openssl rand`, masked, never echoed) → `docker compose up -d --build` → `scripts/smoke_test.py` (waits up to 180 s) → unittest incl. endpoint tests → `docker compose logs` on failure → `down -v` |
| `evals` | per Q9 | own stack bring-up (same steps as `stack`) → `python -m evals.run` with `ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}` → upload `evals/results/` as artifact → summary in job page. Skipped if the secret is absent (forks). `concurrency` group cancels overlapping runs; `timeout-minutes: 30`. |

Actions pinned by version (or SHA); `permissions: contents: read`.

## 10. Step 5 plan: README

`README.md` (English): one-paragraph pitch · mermaid diagram (reuse section 1) · quick start
(`cp .env.example .env`, `docker compose up -d`, `pip install -r requirements.txt`,
`python -m agent report`, `ask`, `chat`, portal URL) · example report excerpt and trace ·
data and anomalies (with the honest "guided recall" limitation from FR3.9) · design decisions
(section 5, condensed) · safety measures · evals and CI badge with latest results, including
failures (constitution IV) · project structure · limitations and out of scope.

## 11. Risks

| Risk | Mitigation |
|------|------------|
| LLM variance makes evals flaky | Matching by `entity_id`, number tolerances, repetitions per Q9, results published honestly. |
| Live evals cost money on every push | Trigger choice (Q9), turn limit, token budget, dedicated key with spend limit. |
| Answer formats (dates, rates) vary | Tolerant parsers; checker unit tests with phrasing variants. |
| Ontop start-up slow in CI | Smoke test polls up to 180 s; Postgres healthcheck gates Ontop. |
| Beta features (`server-side-fallback`) change | Isolated in `agent.py` constants; offline tests assert the request parameters. |

## 12. Open decisions

| ID | Question | Recommended default |
|----|----------|---------------------|
| Q8 | Fail evals on extra (false-positive) findings? | **No.** Report extra findings and a precision figure in the summary; do not fail. Revisit once a few live runs show the typical noise level. |
| Q9 | CI repetitions, pass threshold, trigger, cost cap | **1 run** per trigger, pass = all hard checks; optional `repeats` input (≥ 2 of 3 when 3). Trigger: `workflow_dispatch` + push to `main` touching `agent/`, `evals/`, `ontop/`, `data/` (not PRs). Cost cap: `AGENT_MAX_TURNS=30`, `EVAL_MAX_TOKENS`, dedicated API key with a monthly spend limit. |
| Q6 | API credentials for the first live run | Owner provides key (blocks T3.3/T3.4 live runs and T4.2b). |
