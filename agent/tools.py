"""Tool definitions for the agent and their local implementations."""

from __future__ import annotations

import json
from typing import Any

from .config import ONTOLOGY_FILE
from .sparql import QueryError, run_query

SIGNAL_TYPES = ["batch_complaint_cluster", "test_station_anomaly", "incoming_inspection_trend", "other"]

DESCRIBE_SCHEMA = {
    "name": "describe_schema",
    "description": (
        "Return the OWL ontology (Turtle) of the quality knowledge graph: classes, properties, "
        "links and allowed values. Call this once before writing your first SPARQL query."
    ),
    "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
    "strict": True,
}

RUN_SPARQL = {
    "name": "run_sparql",
    "description": (
        "Run a read-only SPARQL 1.1 SELECT or ASK query against the knowledge graph and return the "
        "result as JSON (columns, rows, row_count, truncated). At most 200 rows are returned, so "
        "aggregate with GROUP BY/COUNT/SUM and use ORDER BY + LIMIT instead of listing raw records. "
        "On a syntax or mapping error the error message is returned; fix the query and retry."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Complete SPARQL query including PREFIX lines."},
            "purpose": {"type": "string", "description": "One short sentence: what this query checks."},
        },
        "required": ["query", "purpose"],
        "additionalProperties": False,
    },
    "strict": True,
}

SUBMIT_REPORT = {
    "name": "submit_report",
    "description": (
        "Submit the final early-warning report. Call exactly once, after the analysis is complete. "
        "Every finding must be backed by query results from this session."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "2-4 sentences for a quality manager."},
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "signal_type": {"type": "string", "enum": SIGNAL_TYPES},
                        "entity_id": {
                            "type": "string",
                            "description": "Id of the affected entity exactly as in the data, "
                                           "e.g. a batchId, stationId or supplierId.",
                        },
                        "title": {"type": "string"},
                        "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                        "evidence": {
                            "type": "string",
                            "description": "Key numbers compared with the baseline, and time window.",
                        },
                        "recommended_action": {"type": "string"},
                    },
                    "required": ["signal_type", "entity_id", "title", "severity", "evidence",
                                 "recommended_action"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["summary", "findings"],
        "additionalProperties": False,
    },
    "strict": True,
}

CHAT_TOOLS = [DESCRIBE_SCHEMA, RUN_SPARQL]
REPORT_TOOLS = [DESCRIBE_SCHEMA, RUN_SPARQL, SUBMIT_REPORT]


def execute(name: str, tool_input: dict[str, Any], endpoint: str) -> tuple[str, bool]:
    """Run one tool. Returns (content for the tool_result, is_error)."""
    try:
        if name == "describe_schema":
            return ONTOLOGY_FILE.read_text(), False
        if name == "run_sparql":
            result = run_query(endpoint, tool_input["query"])
            return json.dumps(result, ensure_ascii=False, separators=(",", ":")), False
        if name == "submit_report":
            return "Report received.", False
        return f"Unknown tool: {name}", True
    except QueryError as e:
        return str(e), True
    except (KeyError, TypeError) as e:
        return f"Invalid input for {name}: {e!r}", True
