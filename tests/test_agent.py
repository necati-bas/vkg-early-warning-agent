"""Agent loop tests with a scripted fake client: no API key, no network."""

import unittest
from types import SimpleNamespace as NS
from unittest import mock

from agent.agent import Agent, AgentError
from agent.config import Settings

SETTINGS = Settings(sparql_endpoint="http://unused", model="claude-opus-5-5", effort="high", max_turns=5)
USAGE = NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0)


def text(t):
    return NS(type="text", text=t)


def tool_use(id_, name, input_):
    return NS(type="tool_use", id=id_, name=name, input=input_)


def response(content, stop_reason):
    return NS(content=content, stop_reason=stop_reason, usage=USAGE, stop_details=None)


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kwargs):
        # Snapshot the messages: the agent mutates the same list later.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


def fake_execute(name, tool_input, endpoint):
    return ('{"rows":[["3175"]]}', False) if name == "run_sparql" else ("ok", False)


@mock.patch("agent.tools.execute", side_effect=fake_execute)
class AgentLoop(unittest.TestCase):
    def test_tool_round_trip_then_answer(self, _):
        client = FakeClient([
            response([tool_use("t1", "run_sparql", {"query": "SELECT", "purpose": "count"})], "tool_use"),
            response([text("There are 3175 vehicles.")], "end_turn"),
        ])
        result = Agent(SETTINGS, client=client).ask("How many vehicles?")
        self.assertEqual(result.text, "There are 3175 vehicles.")
        self.assertEqual([c.name for c in result.trace], ["run_sparql"])
        self.assertEqual(result.usage.requests, 2)
        second = client.calls[1]
        tool_result = second["messages"][-1]["content"][0]
        self.assertEqual((tool_result["type"], tool_result["tool_use_id"]), ("tool_result", "t1"))
        self.assertEqual(second["fallbacks"], "default")
        self.assertEqual(second["output_config"], {"effort": "high"})

    def test_parallel_tool_results_go_back_in_one_message(self, _):
        client = FakeClient([
            response([tool_use("a", "describe_schema", {}),
                      tool_use("b", "run_sparql", {"query": "q", "purpose": "p"})], "tool_use"),
            response([text("done")], "end_turn"),
        ])
        Agent(SETTINGS, client=client).ask("q")
        ids = [r["tool_use_id"] for r in client.calls[1]["messages"][-1]["content"]]
        self.assertEqual(ids, ["a", "b"])

    def test_report_ends_on_submit_report(self, _):
        report = {"summary": "s", "findings": []}
        client = FakeClient([response([tool_use("r", "submit_report", report)], "tool_use")])
        result = Agent(SETTINGS, client=client).daily_report()
        self.assertEqual(result.report, report)
        self.assertEqual(len(client.calls), 1)

    def test_report_nudges_once_when_model_stops_without_submitting(self, _):
        report = {"summary": "s", "findings": []}
        client = FakeClient([
            response([text("Here is my report...")], "end_turn"),
            response([tool_use("r", "submit_report", report)], "tool_use"),
        ])
        result = Agent(SETTINGS, client=client).daily_report()
        self.assertEqual(result.report, report)
        self.assertIn("submit_report", client.calls[1]["messages"][-1]["content"])

    def test_refusal_raises_and_chat_history_is_rolled_back(self, _):
        client = FakeClient([response([], "refusal"),
                             response([text("ok")], "end_turn")])
        agent = Agent(SETTINGS, client=client)
        with self.assertRaises(AgentError):
            agent.ask("bad")
        self.assertEqual(agent.messages, [])
        agent.ask("good")
        self.assertEqual(agent.messages[0], {"role": "user", "content": "good"})

    def test_turn_limit(self, _):
        loop = [response([tool_use(f"t{i}", "run_sparql", {"query": "q", "purpose": "p"})], "tool_use")
                for i in range(5)]
        with self.assertRaisesRegex(AgentError, "5 model turns"):
            Agent(SETTINGS, client=FakeClient(loop)).ask("q")

    def test_max_tokens_raises(self, _):
        with self.assertRaisesRegex(AgentError, "max_tokens"):
            Agent(SETTINGS, client=FakeClient([response([text("...")], "max_tokens")])).ask("q")

    def test_tool_error_is_passed_to_the_model(self, execute):
        execute.side_effect = lambda *a: ("Endpoint returned HTTP 400: bad", True)
        client = FakeClient([
            response([tool_use("t1", "run_sparql", {"query": "q", "purpose": "p"})], "tool_use"),
            response([text("fixed")], "end_turn"),
        ])
        result = Agent(SETTINGS, client=client).ask("q")
        sent = client.calls[1]["messages"][-1]["content"][0]
        self.assertTrue(sent["is_error"])
        self.assertTrue(result.trace[0].is_error)

    def test_report_without_submit_after_nudge_returns_no_report(self, _):
        client = FakeClient([response([text("a")], "end_turn"), response([text("b")], "end_turn")])
        self.assertIsNone(Agent(SETTINGS, client=client).daily_report().report)

    def test_submit_report_with_query_in_same_turn_answers_both(self, _):
        report = {"summary": "s", "findings": []}
        client = FakeClient([response([tool_use("q", "run_sparql", {"query": "q", "purpose": "p"}),
                                       tool_use("r", "submit_report", report)], "tool_use")])
        agent = Agent(SETTINGS, client=client)
        result = agent.daily_report()
        self.assertEqual(result.report, report)
        self.assertEqual([c.name for c in result.trace], ["run_sparql", "submit_report"])

    def test_history_rolled_back_after_failure_mid_loop(self, _):
        client = FakeClient([
            response([tool_use("t1", "run_sparql", {"query": "q", "purpose": "p"})], "tool_use"),
            response([], "refusal"),
        ])
        agent = Agent(SETTINGS, client=client)
        with self.assertRaises(AgentError):
            agent.ask("q")
        self.assertEqual(agent.messages, [])

    def test_follow_up_keeps_history(self, _):
        client = FakeClient([response([text("A1")], "end_turn"), response([text("A2")], "end_turn")])
        agent = Agent(SETTINGS, client=client)
        agent.ask("first")
        agent.ask("second")
        roles = [m["role"] for m in client.calls[1]["messages"]]
        self.assertEqual(roles, ["user", "assistant", "user"])


if __name__ == "__main__":
    unittest.main()
