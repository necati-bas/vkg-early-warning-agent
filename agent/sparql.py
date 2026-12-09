"""Read-only SPARQL client for the Ontop endpoint.

The agent writes the queries, so this module is the safety boundary: only SELECT and ASK
are allowed, federated SERVICE calls are blocked, and large results are truncated before
they reach the model.
"""

from __future__ import annotations

import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request

MAX_ROWS = 200
TIMEOUT_S = 60

# Strings, IRIs, variables and prefixed names are masked before keyword checks, so '#' in
# <https://...#>, a literal "DELETE" or a variable ?copy cannot confuse them. Comments are removed.
_TOKEN = re.compile(
    r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\''
    r'|<[^<>"{}|^`\\\x00-\x20]*>|#[^\n]*|[?$]\w+'
    r"|[A-Za-z][\w.-]*:(?:[\w-]+(?:\.[\w-]+)*)?|:[\w-]+(?:\.[\w-]+)*"
)
_FORBIDDEN = re.compile(r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|ADD|MOVE|COPY|WITH|SERVICE)\b", re.I)
_FORM = re.compile(r"\b(SELECT|ASK|CONSTRUCT|DESCRIBE)\b", re.I)


class QueryError(Exception):
    """The query was rejected locally or by the endpoint. The message is meant for the model."""


def check_read_only(query: str) -> str:
    """Return the query form (SELECT/ASK) or raise QueryError."""
    masked = _TOKEN.sub(lambda m: " " if m.group().startswith("#") else " x ", query)
    if bad := _FORBIDDEN.search(masked):
        raise QueryError(f"Only read-only SELECT/ASK queries are allowed (found {bad.group(1).upper()}).")
    form = _FORM.search(masked)
    if not form or form.group(1).upper() not in ("SELECT", "ASK"):
        raise QueryError("Only SELECT and ASK queries are allowed.")
    return form.group(1).upper()


def run_query(endpoint: str, query: str, max_rows: int = MAX_ROWS) -> dict:
    """Run a query and return a compact, JSON-serialisable result.

    SELECT -> {"columns": [...], "rows": [[...], ...], "row_count": n, "truncated": bool}
    ASK    -> {"boolean": true|false}
    """
    check_read_only(query)
    data = urllib.parse.urlencode({"query": query}).encode()
    req = urllib.request.Request(endpoint, data=data,
                                 headers={"Accept": "application/sparql-results+json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            result = json.load(resp)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace").strip()[:2000]
        raise QueryError(f"Endpoint returned HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise QueryError(f"SPARQL endpoint not reachable at {endpoint}: {e}") from e
    except ValueError as e:  # body is not JSON (e.g. an HTML error page)
        raise QueryError(f"Endpoint returned a non-JSON response: {e}") from e

    if "boolean" in result:
        return {"boolean": result["boolean"]}
    try:
        columns = result["head"]["vars"]
        bindings = result["results"]["bindings"]
    except (KeyError, TypeError) as e:
        raise QueryError(f"Unexpected SPARQL result format (missing {e}).") from e
    rows = [[b[c]["value"] if c in b else None for c in columns] for b in bindings[:max_rows]]
    return {"columns": columns, "rows": rows, "row_count": len(bindings),
            "truncated": len(bindings) > max_rows}
