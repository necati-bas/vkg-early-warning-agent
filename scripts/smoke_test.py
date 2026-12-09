"""Smoke test: query the SPARQL endpoint and check each anomaly against the ground truth.

Usage (stack must be running via `docker compose up -d`):
    python scripts/smoke_test.py [--endpoint http://localhost:8080/sparql]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUERIES = ROOT / "queries"
TRUTH = json.loads((ROOT / "data/csv/anomalies_ground_truth.json").read_text())
ANOMALIES = {a["id"]: a for a in TRUTH["anomalies"]}


def sparql(endpoint: str, query: str) -> list[dict[str, str]]:
    data = urllib.parse.urlencode({"query": query}).encode()
    req = urllib.request.Request(endpoint, data=data,
                                 headers={"Accept": "application/sparql-results+json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.load(resp)
    return [{k: v["value"] for k, v in row.items()} for row in result["results"]["bindings"]]


def run(endpoint: str, name: str) -> list[dict[str, str]]:
    return sparql(endpoint, (QUERIES / f"{name}.rq").read_text())


def wait_for(endpoint: str, timeout: int = 180) -> None:
    deadline = time.time() + timeout
    while True:
        try:
            sparql(endpoint, "SELECT * WHERE {} LIMIT 1")
            return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if time.time() > deadline:
                sys.exit(f"Endpoint {endpoint} not reachable after {timeout}s")
            time.sleep(3)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default="http://localhost:8080/sparql")
    endpoint = parser.parse_args().endpoint
    wait_for(endpoint)

    checks = []

    rows = run(endpoint, "count_vehicles")
    checks.append(("vehicle count", int(rows[0]["vehicles"]), TRUTH["dataset"]["vehicles"]))

    a1 = ANOMALIES["A1"]
    rows = run(endpoint, "a1_water_complaints_by_batch")
    checks.append(("A1 top batch", rows[0]["batchId"], a1["batch_id"]))
    checks.append(("A1 vehicles with complaint", int(rows[0]["vehiclesWithComplaint"]),
                   a1["vehicles_with_water_complaint"]))

    a2 = ANOMALIES["A2"]
    rows = run(endpoint, "a2_calibration_fails_by_station")
    checks.append(("A2 top station", rows[0]["stationId"], a2["station_id"]))

    a3 = ANOMALIES["A3"]
    expected_rejected = sum(m["rejected"] for m in a3["inspection_by_month"].values())
    rows = run(endpoint, "a3_rejected_batches_by_supplier")
    checks.append(("A3 only supplier with rejects", [r["supplierId"] for r in rows], [a3["supplier_id"]]))
    checks.append(("A3 rejected batches", int(rows[0]["rejectedBatches"]), expected_rejected))

    failed = 0
    for name, actual, expected in checks:
        ok = actual == expected
        failed += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: got {actual!r}, expected {expected!r}")
    print(f"\n{len(checks) - failed}/{len(checks)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
