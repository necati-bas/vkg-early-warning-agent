"""Command line: python -m agent {report,ask,chat}."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import anthropic

from .agent import Agent, AgentError, RunResult, ToolCall
from .config import Settings


def print_tool_call(call: ToolCall) -> None:
    status = "ERROR" if call.is_error else "ok"
    detail = call.input.get("purpose", "") if call.name == "run_sparql" else ""
    print(f"  [{call.name}] {detail} ({status}, {call.seconds}s)", file=sys.stderr)


def render_report(report: dict) -> str:
    lines = ["# Early-warning report", "", report["summary"], ""]
    for i, f in enumerate(report["findings"], 1):
        lines += [f"## {i}. [{f['severity'].upper()}] {f['title']}",
                  f"- Signal: {f['signal_type']} | Entity: `{f['entity_id']}`",
                  f"- Evidence: {f['evidence']}",
                  f"- Recommended action: {f['recommended_action']}", ""]
    return "\n".join(lines)


def print_usage(result: RunResult) -> None:
    u = result.usage
    print(f"\n{u.requests} model requests, {len(result.trace)} tool calls | tokens: "
          f"in {u.input_tokens}, cache read {u.cache_read_input_tokens}, "
          f"cache write {u.cache_creation_input_tokens}, out {u.output_tokens}", file=sys.stderr)


def write_json(path: Path, result: RunResult, **payload) -> None:
    payload |= {"trace": [asdict(c) for c in result.trace], "usage": asdict(result.usage)}
    path.write_text(json.dumps(payload, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m agent", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    rep = sub.add_parser("report", help="run the daily early-warning review")
    rep.add_argument("--json", type=Path, help="also write report, trace and usage to this file")
    ask = sub.add_parser("ask", help="answer one deep-dive question")
    ask.add_argument("question")
    ask.add_argument("--json", type=Path, help="also write answer, trace and usage to this file")
    sub.add_parser("chat", help="interactive deep-dive session with follow-up questions")
    args = parser.parse_args()

    agent = Agent(Settings.from_env(), on_tool_call=print_tool_call)
    try:
        if args.command == "report":
            result = agent.daily_report()
            if result.report is None:
                raise AgentError("The model finished without calling submit_report.")
            print(render_report(result.report))
            print_usage(result)
            if args.json:
                write_json(args.json, result, report=result.report)
        elif args.command == "ask":
            result = agent.ask(args.question)
            print(result.text)
            print_usage(result)
            if args.json:
                write_json(args.json, result, question=args.question, answer=result.text)
        else:
            print("Deep-dive chat. Empty line or Ctrl-D to quit.", file=sys.stderr)
            while (question := _read("\n> ")):
                try:
                    result = agent.ask(question)
                    print(result.text)
                    print_usage(result)
                except (AgentError, anthropic.APIError) as e:
                    print(f"Error: {e}", file=sys.stderr)
    except AgentError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except anthropic.AuthenticationError:
        print("Error: no valid Claude API credentials. Set ANTHROPIC_API_KEY in .env.", file=sys.stderr)
        return 1
    except anthropic.RateLimitError:
        print("Error: rate limited by the Claude API, try again later.", file=sys.stderr)
        return 1
    except anthropic.APIStatusError as e:
        print(f"Error: Claude API returned {e.status_code}: {e.message} (request {e.request_id})",
              file=sys.stderr)
        return 1
    except anthropic.APIConnectionError:
        print("Error: could not reach the Claude API.", file=sys.stderr)
        return 1
    return 0


def _read(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


if __name__ == "__main__":
    sys.exit(main())
