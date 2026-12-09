import io
import json
import os
import unittest
from unittest import mock

from agent import tools
from agent.sparql import QueryError, check_read_only, run_query

ENDPOINT = os.environ.get("SPARQL_ENDPOINT", "http://localhost:8080/sparql")
P = "PREFIX : <https://example.org/ew#>\n"


def endpoint_up() -> bool:
    try:
        run_query(ENDPOINT, "ASK {}")
        return True
    except QueryError:
        return False


class ReadOnlyGuard(unittest.TestCase):
    def test_allows_select_and_ask(self):
        self.assertEqual(check_read_only(P + "SELECT ?v WHERE { ?v a :Vehicle }"), "SELECT")
        self.assertEqual(check_read_only(P + "ASK { ?v a :Vehicle }"), "ASK")

    def test_rejects_updates_and_other_forms(self):
        for q in [P + "INSERT DATA { :a :b :c }",
                  P + "DELETE WHERE { ?s ?p ?o }",
                  "DROP ALL",
                  P + "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
                  P + "DESCRIBE :x",
                  "SELECT * WHERE { SERVICE <http://evil.example/sparql> { ?s ?p ?o } }"]:
            with self.subTest(q=q), self.assertRaises(QueryError):
                check_read_only(q)

    def test_keywords_in_iris_strings_variables_and_comments_are_ignored(self):
        q = (P + "# delete old rows? no, just a comment\n"
             "SELECT ?copy ?load WHERE { ?copy :result \"DELETE\" . ?load :x <https://x.org/drop#a> }")
        self.assertEqual(check_read_only(q), "SELECT")

    def test_comparison_operators_do_not_hide_an_update(self):
        with self.assertRaises(QueryError):
            check_read_only("SELECT*{FILTER(1<2)};DELETE{?s?p?o}WHERE{FILTER(3>2)}")

    def test_dotted_local_names_are_not_keywords(self):
        self.assertEqual(check_read_only(P + "SELECT ?x WHERE { ?x :p.copy ?y }"), "SELECT")


class EndpointFailures(unittest.TestCase):
    def test_non_json_body_becomes_query_error(self):
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"<html>oops</html>")):
            with self.assertRaisesRegex(QueryError, "non-JSON"):
                run_query("http://x", "ASK {}")

    def test_connection_reset_becomes_query_error(self):
        with mock.patch("urllib.request.urlopen", side_effect=ConnectionResetError("reset")):
            with self.assertRaisesRegex(QueryError, "not reachable"):
                run_query("http://x", "ASK {}")


@unittest.skipUnless(endpoint_up(), "SPARQL endpoint not running (docker compose up -d)")
class AgainstEndpoint(unittest.TestCase):
    def test_select_returns_compact_rows(self):
        r = run_query(ENDPOINT, P + "SELECT (COUNT(?v) AS ?n) WHERE { ?v a :Vehicle }")
        self.assertEqual(r["columns"], ["n"])
        self.assertEqual(r["rows"], [["3175"]])
        self.assertFalse(r["truncated"])

    def test_default_row_cap_is_200(self):
        r = run_query(ENDPOINT, P + "SELECT ?v WHERE { ?v a :Vehicle }")
        self.assertEqual((len(r["rows"]), r["row_count"], r["truncated"]), (200, 3175, True))

    def test_large_result_is_truncated(self):
        r = run_query(ENDPOINT, P + "SELECT ?v WHERE { ?v a :Vehicle }", max_rows=10)
        self.assertEqual(len(r["rows"]), 10)
        self.assertEqual(r["row_count"], 3175)
        self.assertTrue(r["truncated"])

    def test_bad_query_returns_endpoint_error_to_model(self):
        content, is_error = tools.execute("run_sparql", {"query": "SELECT WHERE {", "purpose": "t"}, ENDPOINT)
        self.assertTrue(is_error)
        self.assertIn("HTTP", content)

    def test_tool_returns_json(self):
        content, is_error = tools.execute(
            "run_sparql", {"query": P + "ASK { ?v a :Vehicle }", "purpose": "t"}, ENDPOINT)
        self.assertFalse(is_error)
        self.assertEqual(json.loads(content), {"boolean": True})

    def test_describe_schema(self):
        content, is_error = tools.execute("describe_schema", {}, ENDPOINT)
        self.assertFalse(is_error)
        self.assertIn(":SupplierBatch a owl:Class", content)


if __name__ == "__main__":
    unittest.main()
