"""Eval runner: python -m evals.run [--only report|deep] [--out DIR].

1. Daily report via the real CLI (`python -m agent report --json`) as a subprocess.
2. Deep dives in-process: one Agent per session id in evals/cases.json, so AC-D3 can follow
   up on AC-D2 in the same conversation.
3. Checks from evals/checks.py; expected values are resolved from the ground-truth JSON at
   runtime. Results go to evals/results/<UTC timestamp>.json, a Markdown summary to stdout
   and $GITHUB_STEP_SUMMARY. Exit code 1 if any hard check failed.

Cost guard: once total tokens (input + output + cache read + cache write) exceed
EVAL_MAX_TOKENS (default 2,000,000), remaining cases fail with "skipped: token budget exceeded".
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import asdict, is_dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agent.config import ROOT
from evals import checks as c

CASES_FILE = ROOT / "evals/cases.json"
DEFAULT_OUT = ROOT / "evals/results"
DEFAULT_MAX_TOKENS = 2_000_000
# Report criteria: check id -> (anomaly id, ground-truth field holding the expected entity id).
REPORT_TARGETS = {"AC-R1": ("A1", "batch_id"), "AC-R2": ("A2", "station_id"),
                  "AC-R3": ("A3", "supplier_id")}
REPORT_TIMEOUT_S = 900
TRACE_CHECKS = (c.check_read_only_trace, c.check_error_recovery, c.check_trace_fields,
                c.check_schema_first)
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens",
              "cache_creation_input_tokens")
SKIPPED = "skipped: token budget exceeded"


# --- expected values --------------------------------------------------------------------

def resolve_ref(ref: dict, gt: dict, root: Path = ROOT) -> Any:
    """Resolve one reference from cases.json against the ground truth (see its description)."""
    if "lookup" in ref:
        lk = ref["lookup"]
        key = str(resolve_ref(lk["key"], gt, root))
        with open(root / lk["csv"], newline="") as fh:
            for row in csv.DictReader(fh):
                if row[lk["key_column"]] == key:
                    return row[lk["value_column"]]
        raise KeyError(f"{key} not found in {lk['csv']}")
    entry = next(a for a in gt["anomalies"] if a["id"] == ref["anomaly"])
    values = [entry]
    for key in ref.get("path", []):
        values = [v for x in values for v in x.values()] if key == "*" else [x[key] for x in values]
    op = ref.get("op", "value")
    if op == "value":
        return values if "*" in ref.get("path", []) else values[0]
    if op == "sum":
        return sum(values)
    if op == "argmax_key":
        mapping = values[0]
        return max(mapping, key=lambda k: mapping[k][ref["by"]])
    raise ValueError(f"unknown op {op!r}")


def check_kwargs(check: dict, gt: dict, root: Path = ROOT) -> tuple[str, dict]:
    """Map a case check to (checks.ANSWER_CHECKS kind, keyword arguments)."""
    kind, exp = check["kind"], check["expected"]
    if kind == "integer":
        return "integer", {"expected": int(resolve_ref(exp, gt, root))}
    if kind == "ids":
        ids = [str(resolve_ref(exp, gt, root))]
        aliases = [str(resolve_ref(a, gt, root)) for a in check.get("aliases", [])]
        return ("any_id", {"expected": ids + aliases}) if aliases else ("ids", {"expected": ids})
    if kind == "rate_pp":
        return "rate", {"expected": float(resolve_ref(exp, gt, root)),
                        "tolerance_pp": float(check.get("tolerance", 1.0))}
    if kind == "date_window":
        return "date_window", {"start": resolve_ref(exp["start"], gt, root),
                               "end": resolve_ref(exp["end"], gt, root),
                               "tolerance_days": int(check.get("tolerance_days", 7))}
    if kind == "month":
        return "month", {"expected": str(resolve_ref(exp, gt, root))}
    raise ValueError(f"unknown check kind {kind!r}")


# --- helpers ------------------------------------------------------------------------------

def _plain(obj: Any) -> Any:
    return asdict(obj) if is_dataclass(obj) else obj


def tokens(usage: dict | None) -> int:
    return sum(int((usage or {}).get(k) or 0) for k in USAGE_KEYS)


def default_report_runner(json_path: Path) -> int:
    """Run the real report CLI from the repo root; returns its exit code."""
    return subprocess.run([sys.executable, "-m", "agent", "report", "--json", str(json_path)],
                          cwd=ROOT, timeout=REPORT_TIMEOUT_S).returncode


def default_agent_factory():
    from agent.agent import Agent
    from agent.config import Settings
    return Agent(Settings.from_env())


def trace_verdicts(traces: dict[str, list], follow_ups: frozenset[str] = frozenset()) -> list[c.Verdict]:
    """Run each trace check per run and aggregate into one verdict per check id.

    Follow-up questions reuse the schema read earlier in their session, so the schema-first
    check skips them."""
    out = []
    for fn in TRACE_CHECKS:
        per_run = {name: fn(trace) for name, trace in traces.items()
                   if not (fn is c.check_schema_first and name in follow_ups)}
        if not per_run:
            continue
        sample = next(iter(per_run.values()))
        failed = {n: v for n, v in per_run.items() if not v.passed}
        detail = ("; ".join(f"{n}: {v.detail}" for n, v in failed.items()) if failed
                  else f"{len(per_run)} runs ok")
        out.append(c.Verdict(sample.check_id, not failed, detail, sample.informational))
    return out


# --- runner -------------------------------------------------------------------------------

def run_report(runner: Callable[[Path], int]) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.json"
        try:
            code = runner(path)
        except subprocess.TimeoutExpired:
            return {"exit_code": None, "error": f"report CLI timed out after {REPORT_TIMEOUT_S}s"}
        except Exception as e:  # noqa: BLE001 - a broken runner must not abort the evals
            return {"exit_code": None, "error": f"report runner failed: {e}"}
        result = {"exit_code": code}
        if code != 0:
            return result | {"error": f"report CLI exited with code {code}"}
        try:
            data = json.loads(path.read_text())
            if not isinstance(data, dict) or not isinstance(data.get("report"), dict):
                raise ValueError("no 'report' object")
        except (OSError, ValueError) as e:
            return result | {"error": f"missing or invalid report JSON: {e}"}
        return result | {k: data.get(k) for k in ("report", "trace", "usage")}


def report_verdicts(rep: dict, gt: dict) -> list[c.Verdict]:
    if rep.get("error"):
        detail = f"no report ({rep['error']})"
        return ([c.Verdict(cid, False, detail) for cid in REPORT_TARGETS]
                + [c.Verdict("AC-R4", False, rep["error"]), c.Verdict("AC-R5", False, detail)])
    anomalies = {a["id"]: a for a in gt["anomalies"]}
    expected = {cid: anomalies[a][field] for cid, (a, field) in REPORT_TARGETS.items()}
    report = rep["report"]
    return ([c.check_entity(report, eid, cid) for cid, eid in expected.items()]
            + [c.check_report_structure(report, rep.get("trace") or []),
               c.check_evidence_numbers(report),
               c.check_extra_findings(report, expected.values())])


def case_verdicts(case: dict, answer: str, gt: dict, root: Path) -> list[c.Verdict]:
    out = []
    for check in case["checks"]:
        kind, kwargs = check_kwargs(check, gt, root)
        v = c.check_answer(kind, f"{case['id']} {check['kind']}", answer, **kwargs)
        out.append(v if check.get("required", True) else replace(v, informational=True))
    return out


def _fail_case(case: dict, detail: str) -> list[c.Verdict]:
    return [c.Verdict(f"{case['id']} {ch['kind']}", False, detail,
                      informational=not ch.get("required", True)) for ch in case["checks"]]


def run_deep_dives(cases: list[dict], gt: dict, agent_factory: Callable[[], Any],
                   spent: int, max_tokens: int, root: Path) -> tuple[list[dict], int]:
    sessions: dict[str, list[dict]] = {}
    for case in cases:
        sessions.setdefault(case.get("session", case["id"]), []).append(case)
    results: dict[str, dict] = {}
    for session, session_cases in sessions.items():
        agent = None
        for case in session_cases:
            res = {"id": case["id"], "session": session, "question": case["question"],
                   "answer": None, "error": None, "trace": [], "usage": {}}
            dep = results.get(case.get("depends_on", ""))
            if spent > max_tokens:
                res["error"] = SKIPPED
            elif dep and dep["error"]:
                res["error"] = f"dependency {dep['id']} failed: {dep['error']}"
            else:
                try:
                    agent = agent or agent_factory()
                    run = agent.ask(case["question"])
                    res |= {"answer": run.text, "trace": [_plain(t) for t in run.trace],
                            "usage": _plain(run.usage)}
                    spent += tokens(res["usage"])
                except Exception as e:  # noqa: BLE001 - one broken case must not lose paid results
                    res["error"] = f"{type(e).__name__}: {e}"
            res["verdicts"] = (_fail_case(case, res["error"]) if res["error"]
                               else case_verdicts(case, res["answer"], gt, root))
            results[case["id"]] = res
    return [results[case["id"]] for case in cases], spent


def run(only: str | None = None, out_dir: Path = DEFAULT_OUT, max_tokens: int = DEFAULT_MAX_TOKENS,
        report_runner: Callable[[Path], int] = default_report_runner,
        agent_factory: Callable[[], Any] = default_agent_factory,
        cases_file: Path = CASES_FILE, root: Path = ROOT,
        now: datetime | None = None) -> tuple[dict, str]:
    """Run the evals; returns (results dict, Markdown summary). Also writes the results file."""
    spec = json.loads(cases_file.read_text())
    gt = json.loads((root / spec["ground_truth"]).read_text())
    verdicts: list[c.Verdict] = []
    traces: dict[str, list] = {}
    spent, report, cases = 0, None, []

    if only in (None, "report"):
        report = run_report(report_runner)
        spent += tokens(report.get("usage"))
        verdicts += report_verdicts(report, gt)
        if report.get("trace") is not None:
            traces["report"] = report["trace"]
    if only in (None, "deep"):
        cases, spent = run_deep_dives(spec["cases"], gt, agent_factory, spent, max_tokens, root)
        for case in cases:
            verdicts += case["verdicts"]
            if case["answer"] is not None:
                traces[case["id"]] = case["trace"]
    verdicts += trace_verdicts(traces, frozenset(x["id"] for x in spec["cases"] if x.get("depends_on")))

    totals = dict.fromkeys(USAGE_KEYS, 0)
    for u in [report and report.get("usage")] + [cs["usage"] for cs in cases]:
        for k in USAGE_KEYS:
            totals[k] += int((u or {}).get(k) or 0)
    totals["total"] = spent
    failed = c.hard_failures(verdicts)
    now = now or datetime.now(timezone.utc)
    results = {
        "started_at": now.isoformat(), "only": only or "all", "max_tokens": max_tokens,
        "passed": not failed, "hard_failures": len(failed), "usage": totals,
        "report": report, "cases": [{**cs, "verdicts": [asdict(v) for v in cs["verdicts"]]}
                                    for cs in cases],
        "verdicts": [asdict(v) for v in verdicts],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(results, indent=2, default=str))
    results["results_file"] = str(path)
    return results, summary(verdicts, totals, path)


def summary(verdicts: list[c.Verdict], totals: dict, path: Path) -> str:
    failed = c.hard_failures(verdicts)
    lines = [f"## Eval results: {'PASS' if not failed else f'FAIL ({len(failed)} hard checks)'}",
             "", "| Check | Result | Detail |", "|---|---|---|"]
    for v in verdicts:
        result = ("pass" if v.passed else "fail") + (" (info)" if v.informational else "")
        detail = " ".join(v.detail.split()).replace("|", "\\|")
        lines.append(f"| {v.check_id} | {result} | {detail[:200]} |")
    lines += ["", f"Tokens: input {totals['input_tokens']}, output {totals['output_tokens']}, "
              f"cache read {totals['cache_read_input_tokens']}, cache write "
              f"{totals['cache_creation_input_tokens']}, total {totals['total']}",
              "", f"Results file: `{path}`", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=("report", "deep"), help="run only a subset")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="results directory")
    args = parser.parse_args(argv)
    max_tokens = int(os.environ.get("EVAL_MAX_TOKENS", DEFAULT_MAX_TOKENS))
    results, md = run(only=args.only, out_dir=args.out, max_tokens=max_tokens)
    print(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(md + "\n")
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
