"""Offline tests for evals/run.py: fake report CLI and fake agents, no network, no API."""

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from agent.agent import AgentError, RunResult, ToolCall, Usage
from evals import run as r

GT = json.loads((r.ROOT / "data/csv/anomalies_ground_truth.json").read_text())
SELECT = "PREFIX : <https://example.org/ew#>\nSELECT ?v WHERE { ?v a :Vehicle }"

GOOD_ANSWERS = {
    "AC-D1": "57 vehicles contain parts from that batch.",
    "AC-D2": "21 vehicles have a water-ingress complaint (36.8 %).",
    "AC-D3": "It was delivered by Supplier Beta.",
    "AC-D4": "PLANT-S-L3-EOL, from 2026-05-18 until 2026-06-12.",
    "AC-D5": "3 batches were rejected, all in June 2026.",
}


def trace():
    return [ToolCall("describe_schema", {}, False, "", 0.1),
            ToolCall("run_sparql", {"query": SELECT, "purpose": "Count"}, False, "", 0.2)]


def finding(entity_id):
    return {"signal_type": "x", "entity_id": entity_id, "title": "t", "severity": "high",
            "evidence": "21 of 57", "recommended_action": "check"}


def report_runner(findings=("B-SUP02-20260302", "PLANT-S-L3-EOL", "SUP-04"), code=0, usage=1000):
    def runner(path: Path) -> int:
        if code == 0:
            path.write_text(json.dumps({
                "report": {"summary": "s", "findings": [finding(f) for f in findings]},
                "trace": [{"name": "describe_schema", "input": {}, "is_error": False},
                          {"name": "submit_report", "input": {}, "is_error": False}],
                "usage": {"input_tokens": usage, "output_tokens": 0}}))
        return code
    return runner


class FakeAgent:
    """Answers by question text; records the questions it got (to verify sessions)."""
    instances = []
    exc = AgentError

    def __init__(self, answers, tokens=100, fail=()):
        self.answers, self.tokens, self.fail, self.asked = answers, tokens, fail, []
        FakeAgent.instances.append(self)

    def ask(self, question):
        case_id = next(c["id"] for c in CASES if c["question"] == question)
        self.asked.append(case_id)
        if case_id in self.fail:
            raise FakeAgent.exc("boom")
        return RunResult(self.answers[case_id], None, trace(), Usage(1, self.tokens, 0, 0, 0))


CASES = json.loads(r.CASES_FILE.read_text())["cases"]
REAL_RUN = r.run


class ResolveExpected(unittest.TestCase):
    def test_value_sum_argmax(self):
        self.assertEqual(r.resolve_ref({"anomaly": "A1", "path": ["affected_vehicles"]}, GT),
                         GT["anomalies"][0]["affected_vehicles"])
        months = GT["anomalies"][2]["inspection_by_month"]
        self.assertEqual(r.resolve_ref({"anomaly": "A3", "op": "sum",
                                        "path": ["inspection_by_month", "*", "rejected"]}, GT),
                         sum(m["rejected"] for m in months.values()))
        self.assertEqual(r.resolve_ref({"anomaly": "A3", "op": "argmax_key",
                                        "path": ["inspection_by_month"], "by": "rejected"}, GT),
                         max(months, key=lambda k: months[k]["rejected"]))

    def test_alias_lookup_and_kinds(self):
        d3 = next(c for c in CASES if c["id"] == "AC-D3")["checks"][0]
        kind, kwargs = r.check_kwargs(d3, GT)
        self.assertEqual(kind, "any_id")
        self.assertEqual(kwargs["expected"], ["SUP-02", "Supplier Beta"])
        d2_rate = next(c for c in CASES if c["id"] == "AC-D2")["checks"][1]
        self.assertEqual(r.check_kwargs(d2_rate, GT),
                         ("rate", {"expected": 0.3684, "tolerance_pp": 1.0}))

    def test_every_case_check_resolves(self):
        for case in CASES:
            for check in case["checks"]:
                kind, _ = r.check_kwargs(check, GT)
                self.assertIn(kind, r.c.ANSWER_CHECKS)


class FullRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        FakeAgent.instances = []
        FakeAgent.exc = AgentError

    def tearDown(self):
        self.tmp.cleanup()

    def run_evals(self, answers=GOOD_ANSWERS, runner=None, max_tokens=10**9, fail=(), tokens=100,
                  only=None):
        return REAL_RUN(only=only, out_dir=self.out, max_tokens=max_tokens,
                     report_runner=runner or report_runner(),
                     agent_factory=lambda: FakeAgent(answers, tokens, fail))

    def by_id(self, results):
        return {v["check_id"]: v for v in results["verdicts"]}

    def test_all_pass_and_outputs(self):
        results, md = self.run_evals()
        self.assertTrue(results["passed"], md)
        self.assertEqual(results["usage"]["total"], 1000 + 5 * 100)
        # d2-d3 share one agent; the other sessions get their own -> 4 agents
        self.assertEqual(sorted(a.asked for a in FakeAgent.instances),
                         [["AC-D1"], ["AC-D2", "AC-D3"], ["AC-D4"], ["AC-D5"]])
        saved = json.loads(Path(results["results_file"]).read_text())
        self.assertTrue(saved["passed"])
        self.assertIn("| AC-R1 | pass |", md)
        self.assertIn("| AC-D3 ids | pass |", md)
        self.assertIn("| AC-T1 | pass |", md)

    def test_hard_failure_exits_1(self):
        answers = GOOD_ANSWERS | {"AC-D1": "About 60 vehicles."}
        with mock.patch.object(r, "run", lambda **kw: self.run_evals(answers=answers)), \
                mock.patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(self.out / "sum.md")}), \
                redirect_stdout(io.StringIO()) as stdout:
            code = r.main([])
        self.assertEqual(code, 1)
        self.assertIn("| AC-D1 integer | fail |", stdout.getvalue())
        self.assertIn("| AC-D1 integer | fail |", (self.out / "sum.md").read_text())

    def test_informational_and_extra_findings_never_fail(self):
        answers = GOOD_ANSWERS | {"AC-D2": "21 vehicles have a complaint."}  # no rate
        runner = report_runner(findings=("B-SUP02-20260302", "PLANT-S-L3-EOL", "SUP-04", "X-1"))
        results, md = self.run_evals(answers=answers, runner=runner)
        self.assertTrue(results["passed"], md)
        self.assertFalse(self.by_id(results)["AC-D2 rate_pp"]["passed"])
        self.assertFalse(self.by_id(results)["extra-findings"]["passed"])

    def test_report_cli_failure(self):
        results, _ = self.run_evals(runner=report_runner(code=1), only="report")
        v = self.by_id(results)
        self.assertFalse(results["passed"])
        self.assertIn("exited with code 1", v["AC-R4"]["detail"])
        self.assertIn("no report", v["AC-R1"]["detail"])

    def test_missing_report_json(self):
        results, _ = self.run_evals(runner=lambda path: 0, only="report")
        self.assertIn("missing or invalid", self.by_id(results)["AC-R4"]["detail"])

    def test_budget_exceeded_skips_remaining(self):
        # report spends 1000, budget 1050: AC-D1 (+100) runs, everything after is skipped
        results, _ = self.run_evals(max_tokens=1050)
        v = self.by_id(results)
        self.assertTrue(v["AC-D1 integer"]["passed"])
        for cid in ("AC-D2 integer", "AC-D3 ids", "AC-D4 date_window", "AC-D5 month"):
            self.assertEqual(v[cid]["detail"], r.SKIPPED)
        self.assertFalse(results["passed"])

    def test_dependency_failure_marks_followup_failed(self):
        results, _ = self.run_evals(fail=("AC-D2",), only="deep")
        cases = {c["id"]: c for c in results["cases"]}
        self.assertIn("AgentError: boom", cases["AC-D2"]["error"])
        self.assertIn("dependency AC-D2 failed", cases["AC-D3"]["error"])
        self.assertFalse(self.by_id(results)["AC-D3 ids"]["passed"])
        self.assertTrue(self.by_id(results)["AC-D4 ids"]["passed"])  # run continues
        session = next(a for a in FakeAgent.instances if "AC-D2" in a.asked)
        self.assertEqual(session.asked, ["AC-D2"])  # AC-D3 never asked

    def test_unexpected_exception_fails_only_its_case(self):
        FakeAgent.exc = RuntimeError
        results, _ = self.run_evals(fail=("AC-D1",), only="deep")
        cases = {c["id"]: c for c in results["cases"]}
        self.assertIn("RuntimeError: boom", cases["AC-D1"]["error"])
        self.assertTrue(self.by_id(results)["AC-D5 integer"]["passed"])
        self.assertTrue(list(self.out.glob("*.json")))  # results still written

    def test_report_timeout(self):
        def hanging(path):
            raise subprocess.TimeoutExpired("agent", r.REPORT_TIMEOUT_S)
        results, _ = self.run_evals(runner=hanging, only="report")
        self.assertIn("timed out", self.by_id(results)["AC-R4"]["detail"] + json.dumps(results))

    def test_schema_first_skipped_for_follow_ups(self):
        no_schema = [{"name": "run_sparql", "input": {"query": SELECT, "purpose": "p"},
                      "is_error": False, "output_preview": "", "seconds": 0}]
        ids = lambda follow_ups: [v.check_id for v in r.trace_verdicts({"AC-D3": no_schema}, follow_ups)
                                  if not v.passed]
        self.assertIn("FR3.1", ids(frozenset()))
        self.assertNotIn("FR3.1", ids(frozenset({"AC-D3"})))


if __name__ == "__main__":
    unittest.main()
