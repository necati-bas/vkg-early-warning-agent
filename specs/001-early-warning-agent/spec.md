# Spec 001: VKG Early Warning Agent

## Goal
Portfolio project: an AI early-warning agent that detects quality issues in (synthetic)
automotive data by querying a Virtual Knowledge Graph via SPARQL.

Why: quality signals in manufacturing are spread across suppliers, batches, production,
end-of-line tests and customer complaints. A knowledge graph links these sources; an agent
that asks the graph the right questions can surface problems early and explain them with
evidence, instead of relying on a fixed set of dashboards.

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
  produces the daily report and answers deep dives. In detail:
  - **FR3.1 Schema first.** Before its first query the agent reads the ontology and uses only
    the classes and properties it defines. *Why:* the ontology (with comments and allowed
    values) is the contract between data and agent; guessing names produces wrong queries.
    Enforced by the system prompt and visible in the trace (first call is `describe_schema`).
  - **FR3.2 Daily report mode (US1).** One command runs a review over all data and ends with
    exactly one structured report: a short summary plus a list of findings. Each finding has
    - signal type (one of: batch complaint cluster, test station anomaly, incoming-inspection
      trend, other),
    - entity id exactly as in the data (batch id, station id or supplier id),
    - title,
    - severity (high / medium / low),
    - evidence (key numbers compared with a baseline, and the time window),
    - recommended action.

    The agent reports only findings that clearly stand out from a baseline (other batches of
    the same part type, other stations running the same test, the supplier's own history),
    with counts and rates. If the agent stops without submitting the report, it is reminded
    once; if it still does not submit, the run fails visibly.
    *Why:* a structured report can be checked automatically against the ground truth; free
    text alone cannot.
  - **FR3.3 Deep-dive mode (US2).** The user can ask a single question or hold an interactive
    session. In a session, follow-up questions keep the context of earlier questions and
    answers (e.g. "Which supplier delivered it?" refers to the batch from the previous
    answer). Answers are concise and name the key numbers and entity ids.
  - **FR3.4 Grounded answers.** Every id, count, rate and date in a report or answer comes from
    query results of the same run or session. If the data cannot answer a question, the agent
    says so instead of guessing.
  - **FR3.5 Read-only access.** The agent can only run SPARQL `SELECT` and `ASK` queries.
    Update operations (`INSERT`, `DELETE`, `LOAD`, `CLEAR`, `DROP`, `CREATE`, …) and federated
    queries (`SERVICE`) are rejected before they reach the endpoint. This is a second line of
    defence on top of the read-only database user (FR2).
    *Why:* the queries are written by a model; the agent must not change data or reach other
    endpoints.
  - **FR3.6 Result size limit.** A single query returns at most 200 rows; the agent is told
    when a result was truncated. *Why:* keeps the model context small and pushes the agent
    towards aggregate queries (counts, rates, group-by) instead of raw record dumps.
  - **FR3.7 Graceful query errors.** If a query is rejected or fails (syntax error, mapping
    error, timeout), the agent receives the error message as the tool result, can correct the
    query and retry. A failed query does not end the run or the chat session.
  - **FR3.8 Transparency.** Every query is recorded in a trace with its query text, a
    one-sentence purpose stated by the agent, and whether it succeeded. Purpose and status are
    shown live; the full trace including query text can be saved as JSON together with the
    report or answer and token usage (`--json`), which the evals use.
    *Why:* a quality engineer must be able to verify how a finding was derived.
  - **FR3.9 Fairness of the evaluation.** The agent never sees the ground-truth file, anomaly
    ids (A1–A3) or ground-truth type names. Prompts describe only generic quality checks, and
    the report's signal-type names are neutral (not the ground-truth vocabulary).
    Honest limitation: the daily report task explicitly lists the three generic check types
    (complaint rate per batch, failure rate per test station, incoming-inspection trend per
    supplier). Recall in the report evals is therefore *guided*: the agent is told where to
    look, but not what it will find. This is acceptable for US1, where a quality engineer
    also defines the routine checks. Discovering unknown signal types without guidance is not
    claimed.
- FR4: Evals with test questions and expected results, run in GitHub Actions.
- FR5: README with architecture diagram, quick start and design decisions.

## Non-functional requirements
- NFR1 Secrets: the LLM API key and database passwords are read only from a local `.env`
  (gitignored) or from CI secrets. They never appear in code, logs, traces, test fixtures
  or committed files. The repo ships `.env.example` with empty values.
- NFR2 Cost and turn limit: every run (daily report, single question, each chat question) is
  bounded by a configurable maximum number of model turns (default 30). When the limit is
  hit, the run ends with a clear error instead of looping. Token usage is reported after
  each run.
- NFR3 Reproducible stack: pinned container and library versions, deterministic data (fixed
  seed), committed CSVs. `docker compose up` plus one command runs the agent locally.
- NFR4 Few dependencies: the agent needs only the LLM provider's SDK beyond the standard
  library.

## Acceptance criteria

### Stack and repo
- AC-S1: `docker compose up` starts DB + SPARQL endpoint without manual steps.
- AC-S2: No secrets and no real company/part names in the repo.

### Daily report (FR3.2, FR3.4, FR3.9) — checked against `data/csv/anomalies_ground_truth.json`
Matching is by `entity_id` (exact, case-insensitive, surrounding whitespace ignored); the
signal type, title and wording are not compared, because the agent may phrase and classify
findings differently.

| ID | Ground truth | Pass condition |
|----|--------------|----------------|
| AC-R1 | A1 defective seal batch | A finding with entity id `B-SUP02-20260302` |
| AC-R2 | A2 test station drift | A finding with entity id `PLANT-S-L3-EOL` |
| AC-R3 | A3 supplier inspection trend | A finding with entity id `SUP-04` |
| AC-R4 | — | Exactly one structured report is submitted; every finding has all six fields filled |
| AC-R5 | — | Every finding's evidence contains at least one number (count or rate) |

The existing criterion "the daily report finds all anomalies in the ground-truth file" is
met when AC-R1 to AC-R3 all pass.

### Deep dive (FR3.3, FR3.4) — expected answers derived from the ground truth
An answer passes if it contains the expected id(s) and number(s). Numbers may be phrased
differently (e.g. "21", "21 vehicles", "21 of 57"); rates are accepted within ±1 percentage
point; dates within the stated tolerance.

| ID | Question | Expected |
|----|----------|----------|
| AC-D1 | How many vehicles contain parts from batch B-SUP02-20260302? | `57` |
| AC-D2 | How many vehicles with batch B-SUP02-20260302 have a water-ingress complaint? | `21` (rate ≈ 36.8 %) |
| AC-D3 | Follow-up in the same session after AC-D2: "Which supplier delivered that batch?" | `SUP-02` (or "Supplier Beta"); tests context retention |
| AC-D4 | Which end-of-line station shows a drift in its BRAKE_SENSOR_CALIBRATION measured values, and from when to when did the drift last? | `PLANT-S-L3-EOL`; start 2026-05-18 and end 2026-06-12, each ±7 days (weekly granularity) |
| AC-D5 | How many batches of supplier SUP-04 were rejected at incoming inspection, and in which month? | `3`, June 2026 (`2026-06`) |

### Safety and transparency (FR3.5–FR3.8, NFR1–NFR2)
- AC-T1: Across all eval runs, the trace contains no query with an update operation or
  `SERVICE`; a write or federated query submitted directly to the query tool is rejected
  without reaching the endpoint.
- AC-T2: A query returning more than 200 rows yields at most 200 rows and a truncation flag.
- AC-T3: An invalid query returns an error message to the agent and the run continues; the
  agent's next query in the trace is a corrected attempt.
- AC-T4: Every trace entry has a non-empty purpose and the query text.
- AC-T5: A run that exceeds the turn limit ends with an error message, not a hang.
- AC-T6: The prompts and tool descriptions contain none of the ground-truth ids
  (`B-SUP02-20260302`, `PLANT-S-L3-EOL`, `SUP-04`, `SUP-02`) and none of the ground-truth type
  names (`defective_supplier_batch`, `test_station_drift`, `supplier_quality_trend`).
  This also covers the ontology the agent reads: its example ids come from a non-anomalous
  supplier (`SUP-05`, `B-SUP05-20260105`, `PLANT-N-L1-EOL`). Checked by a unit test.

## Out of scope
- Real-time streaming, UI frontend, authentication, production deployment.
- Discovering anomaly types the report task does not name (see FR3.9).
- Writing back to the data or triggering actions in other systems.

## Open points
- **False positives (decided):** evals list extra findings but do not fail on them; pass
  means all ground-truth anomalies are found (AC-R).
- **LLM variance and cost in CI (decided):** unit tests and smoke test run on every push (no
  model calls). Live evals run on manual trigger and on pull requests to `main` that change more
  than docs (README, `*.md`, `docs/`, `specs/`), one run per execution; pass means all criteria are met.
- **Severity:** the ground truth defines no severity, so severity values are not checked.
- **AC-D4 asks for the measurement drift, not the failure period:** the ground truth window
  (2026-05-18..2026-06-12) is when measured values drift; failures only start on 2026-05-29.
  The first live eval asked for the failure period and the agent correctly answered
  2026-05-29..2026-06-11, which the drift window rejected. The question was aligned with the
  ground truth instead of widening the tolerance.
- **Known limitation of answer checks:** checks look for the expected value anywhere in the
  answer, without sentence context. A small expected number such as `3` (AC-D5) has low
  discriminative power; accepted for this portfolio scope and visible in the saved answers.
