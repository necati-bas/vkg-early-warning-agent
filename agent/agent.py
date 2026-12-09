"""Agent loop on the Claude Messages API with client-side tools.

A manual loop (instead of the SDK's beta tool runner) keeps every SPARQL call visible: each one
is recorded in a trace that the CLI prints and the evals (step 4) can inspect.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

import anthropic

from . import tools
from .config import Settings
from .prompts import DAILY_REPORT_TASK, SYSTEM

MAX_TOKENS = 16000
# On a safety refusal the API re-runs the request on a fallback model chosen by refusal category.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AgentError(Exception):
    pass


@dataclass
class ToolCall:
    name: str
    input: dict[str, Any]
    is_error: bool
    output_preview: str
    seconds: float


@dataclass
class Usage:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    def add(self, u: Any) -> None:
        self.requests += 1
        self.input_tokens += u.input_tokens or 0
        self.output_tokens += u.output_tokens or 0
        self.cache_read_input_tokens += u.cache_read_input_tokens or 0
        self.cache_creation_input_tokens += u.cache_creation_input_tokens or 0


@dataclass
class RunResult:
    text: str
    report: dict[str, Any] | None
    trace: list[ToolCall]
    usage: Usage


@dataclass
class Agent:
    settings: Settings
    client: Any = field(default_factory=anthropic.Anthropic)
    on_tool_call: Callable[[ToolCall], None] | None = None
    messages: list[dict[str, Any]] = field(default_factory=list)

    def daily_report(self) -> RunResult:
        """One-shot review of all data. Ends when the model calls submit_report."""
        return self._run([{"role": "user", "content": DAILY_REPORT_TASK}], tools.REPORT_TOOLS,
                         require_report=True)

    def ask(self, question: str) -> RunResult:
        """Deep-dive question. History is kept, so follow-up questions work."""
        checkpoint = len(self.messages)
        self.messages.append({"role": "user", "content": question})
        try:
            return self._run(self.messages, tools.CHAT_TOOLS)
        except Exception:
            # Drop the failed exchange so the history stays valid for the next question.
            del self.messages[checkpoint:]
            raise

    def _run(self, messages: list[dict[str, Any]], tool_defs: list[dict],
             require_report: bool = False) -> RunResult:
        trace: list[ToolCall] = []
        usage = Usage()
        nudged = False
        for _ in range(self.settings.max_turns):
            response = self.client.beta.messages.create(
                model=self.settings.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM,
                tools=tool_defs,
                messages=messages,
                output_config={"effort": self.settings.effort},
                cache_control={"type": "ephemeral"},  # caches system + tools + history prefix
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
            usage.add(response.usage)
            # Append the full content (thinking and fallback blocks included), not just the text.
            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "refusal":
                category = getattr(response.stop_details, "category", None)
                raise AgentError(f"The model declined the request (category: {category}).")
            if response.stop_reason == "max_tokens":
                raise AgentError("Response hit max_tokens before finishing.")

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if not tool_uses:
                if require_report and not nudged:
                    # tool_choice cannot force a call on this model, so ask once more.
                    nudged = True
                    messages.append({"role": "user", "content": "Call submit_report now with your findings."})
                    continue
                return RunResult(_text(response.content), None, trace, usage)

            results, report = [], None
            for block in tool_uses:
                started = time.monotonic()
                content, is_error = tools.execute(block.name, block.input, self.settings.sparql_endpoint)
                call = ToolCall(block.name, block.input, is_error, content[:300],
                                round(time.monotonic() - started, 2))
                trace.append(call)
                if self.on_tool_call:
                    self.on_tool_call(call)
                if block.name == "submit_report" and not is_error:
                    report = block.input
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": content, "is_error": is_error})
            # All results of one turn go back in a single user message.
            messages.append({"role": "user", "content": results})

            if report is not None:
                return RunResult(_text(response.content), report, trace, usage)

        raise AgentError(f"No final answer after {self.settings.max_turns} model turns.")


def _text(content: list[Any]) -> str:
    return "\n".join(b.text for b in content if b.type == "text").strip()
