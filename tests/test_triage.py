"""Agent v3: the request is sorted out in the plan step, before any tool is called."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from oabench.agent.loop import AgentResult, triage_answer
from oabench.agent.prompts import (
    AGENT_VERSIONS,
    NOT_A_SEARCH_MESSAGE,
    PLAN_SYSTEM,
    PLAN_SYSTEM_V3,
    TOO_VAGUE_MESSAGE,
)
from oabench.agent.runner import ask
from oabench.catalog import Catalog
from oabench.llm.types import LLMResponse, Message, ToolCall, ToolSpec


class ScriptedLLM:
    model = "scripted"

    def __init__(self, *responses: LLMResponse) -> None:
        self._responses = list(responses)
        self.plan_systems: list[str] = []
        self.calls = 0

    def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        force_tool: str | None = None,
    ) -> LLMResponse:
        self.calls += 1
        if not tools:
            self.plan_systems.append(system)
        return self._responses.pop(0)


def plan(**fields: Any) -> LLMResponse:
    return LLMResponse(text=json.dumps(fields), tool_calls=[], input_tokens=10, output_tokens=5)


def submit_abstained() -> LLMResponse:
    call = ToolCall("submit_answer", {"status": "abstained", "message": "Rien."})
    return LLMResponse(text="", tool_calls=[call], input_tokens=10, output_tokens=5)


def run(catalog: Catalog, llm: ScriptedLLM, version: str) -> AgentResult:
    return asyncio.run(ask("question", llm, catalog, version=version))


def test_versions_pair_a_plan_prompt_with_the_triage_switch() -> None:
    assert AGENT_VERSIONS["v2"] == (PLAN_SYSTEM, False)
    assert AGENT_VERSIONS["v3"] == (PLAN_SYSTEM_V3, True)
    assert "request_type" in PLAN_SYSTEM_V3 and "request_type" not in PLAN_SYSTEM


def test_too_vague_ends_the_run_after_one_model_call_with_the_models_question(
    catalog: Catalog,
) -> None:
    llm = ScriptedLLM(plan(request_type="too_vague", clarification_question="Quel sujet ?"))
    result = run(catalog, llm, "v3")
    assert result.stop_reason == "needs_clarification"
    assert (result.steps, result.tool_calls, llm.calls) == (1, 0, 1)
    assert result.answer is not None
    assert result.answer.clarification_question == "Quel sujet ?"
    assert result.answer.message == TOO_VAGUE_MESSAGE
    assert result.ranking == []


def test_not_a_search_gets_a_fixed_message_whatever_the_model_wrote(catalog: Catalog) -> None:
    llm = ScriptedLLM(
        plan(request_type="not_a_search", message="La capitale est Canberra.", keywords=["x"])
    )
    result = run(catalog, llm, "v3")
    assert result.stop_reason == "abstained"
    assert result.answer is not None and result.answer.message == NOT_A_SEARCH_MESSAGE
    assert "Canberra" not in result.answer.message
    assert (result.steps, result.tool_calls) == (1, 0)


def test_a_search_request_goes_on_to_the_tools(catalog: Catalog) -> None:
    llm = ScriptedLLM(plan(request_type="search", keywords=["écoles"]), submit_abstained())
    result = run(catalog, llm, "v3")
    assert result.stop_reason == "abstained"
    assert llm.calls == 2  # the plan, then the agent step


def test_triage_fails_open_on_anything_unexpected() -> None:
    assert triage_answer({}) is None
    assert triage_answer({"request_type": "Too_Vague", "clarification_question": "?"}) is None
    assert triage_answer({"request_type": "too_vague"}) is None  # no question to ask
    assert triage_answer({"request_type": "too_vague", "clarification_question": "  "}) is None
    assert triage_answer({"request_type": "too_vague", "clarification_question": 3}) is None
    assert triage_answer({"unparsed": "not json"}) is None
    assert triage_answer({"request_type": ["not_a_search"]}) is None


def test_clarification_question_is_trimmed_and_bounded() -> None:
    answer = triage_answer({"request_type": "too_vague", "clarification_question": " " + "x" * 500})
    assert answer is not None and len(answer.clarification_question) == 300


def test_v2_ignores_the_request_type(catalog: Catalog) -> None:
    llm = ScriptedLLM(plan(request_type="not_a_search"), submit_abstained())
    result = run(catalog, llm, "v2")
    assert llm.calls == 2  # v2 does not triage: the agent step still runs
    assert result.stop_reason == "abstained"
    assert llm.plan_systems == [PLAN_SYSTEM]


def test_v3_sends_the_v3_plan_prompt(catalog: Catalog) -> None:
    llm = ScriptedLLM(plan(request_type="too_vague", clarification_question="?"))
    run(catalog, llm, "v3")
    assert llm.plan_systems == [PLAN_SYSTEM_V3]
