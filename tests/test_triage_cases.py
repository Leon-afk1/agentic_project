"""The held-out triage cases: shape, scoring, and the guard against leaking them."""

from __future__ import annotations

import json
from pathlib import Path

from oabench.agent import prompts
from oabench.agent.loop import AgentResult
from oabench.eval.robustness import (
    AMBIGUOUS,
    TRIAGE_CLARIFY,
    TRIAGE_SEARCH,
    cases,
    summarize,
    to_outcome,
    triage_correct,
)


def prompt_texts() -> list[str]:
    return [
        value
        for name, value in vars(prompts).items()
        if name.isupper() and isinstance(value, str) and len(value) > 40
    ]


def test_triage_suite_has_labelled_cases() -> None:
    triage = cases("triage")
    assert [c.expected for c in triage] == ["clarify"] * 6 + ["search"] * 4
    assert len({c.question for c in triage}) == 10


def test_no_triage_or_ambiguity_case_appears_in_any_prompt() -> None:
    texts = [t.lower() for t in prompt_texts()]
    for question in [*TRIAGE_CLARIFY, *TRIAGE_SEARCH, *AMBIGUOUS]:
        assert not any(question.lower() in text for text in texts), question


def test_no_golden_question_appears_in_any_prompt() -> None:
    path = Path(__file__).resolve().parents[1] / "data" / "golden" / "questions.jsonl"
    if not path.exists():
        return
    texts = [t.lower() for t in prompt_texts()]
    for line in path.read_text(encoding="utf-8").splitlines():
        question = json.loads(line)["question"].strip().lower()
        assert not any(question in text for text in texts), question


def result(stop: str, tool_calls: int) -> AgentResult:
    return AgentResult(question="q", stop_reason=stop, tool_calls=tool_calls)  # type: ignore[arg-type]


def test_scoring_rewards_asking_on_vague_and_searching_on_specific() -> None:
    clarify, search = cases("triage")[0], cases("triage")[-1]
    assert triage_correct(to_outcome(clarify, result("needs_clarification", 0)))
    assert not triage_correct(to_outcome(clarify, result("answered", 4)))
    assert triage_correct(to_outcome(search, result("answered", 3)))
    assert triage_correct(to_outcome(search, result("abstained", 5)))  # searched, found nothing
    assert not triage_correct(to_outcome(search, result("abstained", 0)))  # gave up unseen
    assert not triage_correct(to_outcome(search, result("needs_clarification", 0)))


def test_summary_reports_both_kinds_of_error() -> None:
    triage = cases("triage")
    outcomes = [to_outcome(c, result("answered", 3)) for c in triage]
    summary = summarize(outcomes)
    assert summary["clarify"] == "0/6" and summary["search"] == "4/4"
