import unittest

from agent.agent import ToolCall
from evals import checks as c

P = "PREFIX : <https://example.org/ew#>\n"
SELECT = P + "SELECT ?v WHERE { ?v a :Vehicle }"


def finding(entity_id="B-SUP02-20260302", **overrides):
    f = {"signal_type": "batch_complaint_cluster", "entity_id": entity_id, "title": "Seal batch",
         "severity": "high", "evidence": "21 of 57 vehicles (36.8 %)", "recommended_action": "Block"}
    return f | overrides


def call(name="run_sparql", query=SELECT, purpose="Count vehicles", is_error=False):
    inp = {"query": query, "purpose": purpose} if name == "run_sparql" else {}
    return {"name": name, "input": inp, "is_error": is_error, "output_preview": "", "seconds": 0.1}


class ReportChecks(unittest.TestCase):
    def test_entity_match_is_case_and_space_insensitive(self):
        report = {"findings": [finding(" b-sup02-20260302 "), finding("PLANT-S-L3-EOL")]}
        self.assertTrue(c.check_entity(report, "B-SUP02-20260302", "AC-R1").passed)
        self.assertTrue(c.check_entity(report, "PLANT-S-L3-EOL", "AC-R2").passed)
        self.assertFalse(c.check_entity(report, "SUP-04", "AC-R3").passed)

    def test_entity_must_be_equal_not_substring(self):
        report = {"findings": [finding("SUP-04 / B-SUP04-20260601")]}
        self.assertFalse(c.check_entity(report, "SUP-04", "AC-R3").passed)
        self.assertFalse(c.check_entity(None, "SUP-04", "AC-R3").passed)

    def test_structure(self):
        self.assertTrue(c.check_report_structure({"findings": [finding()]}).passed)
        self.assertFalse(c.check_report_structure(None).passed)
        self.assertFalse(c.check_report_structure({"findings": []}).passed)
        verdict = c.check_report_structure({"findings": [finding(title=" ")]})
        self.assertFalse(verdict.passed)
        self.assertIn("title", verdict.detail)

    def test_structure_counts_submit_calls_in_trace(self):
        report = {"findings": [finding()]}
        one = [call(), call("submit_report", is_error=True), call("submit_report")]
        self.assertTrue(c.check_report_structure(report, one).passed)
        self.assertFalse(c.check_report_structure(report, one + [call("submit_report")]).passed)

    def test_evidence_needs_a_number(self):
        self.assertTrue(c.check_evidence_numbers({"findings": [finding()]}).passed)
        bad = {"findings": [finding(), finding("SUP-04", evidence="Defects rise steadily.")]}
        verdict = c.check_evidence_numbers(bad)
        self.assertFalse(verdict.passed)
        self.assertIn("SUP-04", verdict.detail)

    def test_digits_inside_an_id_are_not_a_number(self):
        only_id = {"findings": [finding(evidence="Batch B-SUP02-20260302 shows complaints.")]}
        self.assertFalse(c.check_evidence_numbers(only_id).passed)

    def test_extra_findings_are_informational(self):
        report = {"findings": [finding(), finding("SUP-06")]}
        verdict = c.check_extra_findings(report, ["B-SUP02-20260302", "SUP-04"])
        self.assertTrue(verdict.informational)
        self.assertIn("SUP-06", verdict.detail)
        self.assertIn("0.50", verdict.detail)
        self.assertEqual(c.hard_failures([verdict]), [])


class AnswerChecks(unittest.TestCase):
    def test_integer_is_standalone(self):
        for text in ["21 vehicles", "There are 21.", "(21/57)", "count: 21, rate 36.8%", "**21**"]:
            self.assertTrue(c.check_integer("AC-D2", text, 21).passed, text)
        for text in ["210 vehicles", "in 2021", "21.5 on average", "B-SUP02-20260302",
                     "on 2026-05-21", "SUP21"]:
            self.assertFalse(c.check_integer("AC-D2", text, 21).passed, text)

    def test_integer_with_thousands_separator(self):
        self.assertTrue(c.check_integer("x", "3,175 vehicles in total", 3175).passed)
        self.assertTrue(c.check_integer("x", "3175 vehicles", 3175).passed)
        self.assertFalse(c.check_integer("x", "3,175 vehicles", 175).passed)

    def test_rate_tolerance(self):
        for text in ["36.8%", "a rate of 36.84 %", "0.368", "37.5 percent", "about 36%"]:
            self.assertTrue(c.check_rate("AC-D2", text, 0.3684).passed, text)
        for text in ["38.0%", "0.35", "no rate given", "21 of 57"]:
            self.assertFalse(c.check_rate("AC-D2", text, 0.3684).passed, text)

    def test_ids(self):
        text = "Station plant-s-l3-eol, test BRAKE_SENSOR_CALIBRATION."
        self.assertTrue(c.check_ids("AC-D4", text, ["PLANT-S-L3-EOL"]).passed)
        self.assertFalse(c.check_ids("AC-D4", text, ["PLANT-S-L3-EOL", "SUP-04"]).passed)
        self.assertFalse(c.check_ids("x", "PLANT-S-L3-EOLX", ["PLANT-S-L3-EOL"]).passed)

    def test_any_id_with_name_variant(self):
        expected = ["SUP-02", "Supplier Beta"]
        self.assertTrue(c.check_any_id("AC-D3", "It came from SUP-02.", expected).passed)
        self.assertTrue(c.check_any_id("AC-D3", "Delivered by supplier\nBeta.", expected).passed)
        self.assertFalse(c.check_any_id("AC-D3", "Batch B-SUP02-20260302", expected).passed)

    def test_month(self):
        for text in ["in 2026-06", "June 2026", "jun 2026", "in June, 2026", "Jun. 2026",
                     "All 3 were rejected in June.", "Jun '26"]:
            self.assertTrue(c.check_month("AC-D5", text, "2026-06").passed, text)
        for text in ["2026-05", "June 2025", "July 2026", "2026-061", "in June 2025", "Jun '25"]:
            self.assertFalse(c.check_month("AC-D5", text, "2026-06").passed, text)

    def test_date_window_formats(self):
        for text in ["From 2026-05-18 to 2026-06-12.",
                     "between May 18, 2026 and June 12, 2026",
                     "18 May 2026 - 12 June 2026",
                     "from May 20th until Jun 9",
                     "week of 2026-05-11 through 2026-06-19"]:
            verdict = c.check_date_window("AC-D4", text, "2026-05-18", "2026-06-12")
            self.assertTrue(verdict.passed, f"{text}: {verdict.detail}")

    def test_date_window_rejects_out_of_tolerance_or_missing_end(self):
        for text in ["From 2026-05-01 to 2026-06-12.", "Since May 18, 2026.",
                     "2026-05-18 to 2026-06-30", "no dates at all"]:
            self.assertFalse(c.check_date_window("AC-D4", text, "2026-05-18", "2026-06-12").passed,
                             text)

    def test_dispatch_by_kind(self):
        self.assertTrue(c.check_answer("integer", "AC-D1", "57 vehicles", expected=57).passed)
        verdict = c.check_answer("date_window", "AC-D4", "May 18 to June 12",
                                 start="2026-05-18", end="2026-06-12", tolerance_days=7)
        self.assertEqual((verdict.check_id, verdict.passed), ("AC-D4", True))
        with self.assertRaises(KeyError):
            c.check_answer("unknown", "x", "")


class TraceChecks(unittest.TestCase):
    def test_read_only(self):
        self.assertTrue(c.check_read_only_trace([call("describe_schema"), call()]).passed)
        bad = [call(), call(query=P + "DELETE WHERE { ?s ?p ?o }", is_error=True)]
        self.assertFalse(c.check_read_only_trace(bad).passed)
        service = P + "SELECT * WHERE { SERVICE <http://x/sparql> { ?s ?p ?o } }"
        self.assertFalse(c.check_read_only_trace([call(query=service)]).passed)

    def test_error_recovery(self):
        verdict = c.check_error_recovery([call(), call()])
        self.assertTrue(verdict.passed)
        self.assertIn("not applicable", verdict.detail)
        self.assertTrue(c.check_error_recovery([call(is_error=True), call()]).passed)
        self.assertFalse(c.check_error_recovery([call(), call(is_error=True)]).passed)
        self.assertFalse(c.check_error_recovery(
            [call(is_error=True), call(), call(is_error=True), call("submit_report")]).passed)

    def test_trace_fields(self):
        self.assertTrue(c.check_trace_fields([call("describe_schema"), call()]).passed)
        self.assertFalse(c.check_trace_fields([call(), call(purpose="  ")]).passed)
        self.assertFalse(c.check_trace_fields([call(query="")]).passed)

    def test_schema_first_is_informational(self):
        self.assertTrue(c.check_schema_first([call("describe_schema"), call()]).passed)
        verdict = c.check_schema_first([call(), call("describe_schema")])
        self.assertFalse(verdict.passed)
        self.assertTrue(verdict.informational)
        self.assertEqual(c.hard_failures([verdict]), [])

    def test_accepts_toolcall_objects(self):
        trace = [ToolCall("describe_schema", {}, False, "", 0.1),
                 ToolCall("run_sparql", {"query": SELECT, "purpose": "Count"}, False, "", 0.2)]
        for check in (c.check_read_only_trace, c.check_error_recovery,
                      c.check_trace_fields, c.check_schema_first):
            self.assertTrue(check(trace).passed, check.__name__)


if __name__ == "__main__":
    unittest.main()
