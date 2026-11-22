"""The grading mode is recorded, so that agreement is computed on blind grades only."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from oabench.catalog import Catalog
from oabench.eval.agreement import compare
from oabench.eval.golden import Question
from oabench.eval.pool import Candidate, Judgment, judge, load_judgments, save_pool


def question(qid: str) -> Question:
    return Question.model_validate(
        {
            "id": qid,
            "question": qid,
            "level": "easy",
            "source": "need",
            "status": "validated",
            "split": "dev",
        }
    )


def scripted(*answers: str) -> Callable[[str], str]:
    remaining = list(answers)
    return lambda _prompt: remaining.pop(0)


def pool(tmp_path: Path) -> Path:
    path = tmp_path / "pool.jsonl"
    save_pool(path, [Candidate(question_id="d1", uuid=u, found_by={}) for u in ("a", "b", "c")])
    return path


def test_blind_grades_are_recorded_as_blind(tmp_path: Path, catalog: Catalog) -> None:
    out = tmp_path / "j.jsonl"
    judge(pool(tmp_path), out, [question("d1")], catalog, ask=scripted("2", "0", "1"), show=print)
    assert {j.mode for j in load_judgments(out)} == {"blind"}


def test_review_distinguishes_accepted_and_changed_grades(tmp_path: Path, catalog: Catalog) -> None:
    out = tmp_path / "j.jsonl"
    # The order of candidates is shuffled, so every candidate gets the same suggestion.
    suggestions = {("d1", u): 2 for u in ("a", "b", "c")}
    judge(
        pool(tmp_path), out, [question("d1")], catalog,
        ask=scripted("", "1", ""), show=lambda _l: None, suggestions=suggestions,
    )  # fmt: skip
    recorded = sorted((j.grade, j.mode) for j in load_judgments(out))
    assert recorded == [(1, "review_changed"), (2, "review_accepted"), (2, "review_accepted")]


def test_files_written_before_the_field_existed_still_load_and_keep_their_shape(
    tmp_path: Path, catalog: Catalog
) -> None:
    out = tmp_path / "j.jsonl"
    out.write_text('{"question_id":"d1","uuid":"a","grade":2}\n', encoding="utf-8")
    judge(pool(tmp_path), out, [question("d1")], catalog, ask=scripted("0", "1"), show=print)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == '{"question_id":"d1","uuid":"a","grade":2}'  # untouched: no "mode":null
    assert [j.mode for j in load_judgments(out)] == [None, "blind", "blind"]


def test_blind_only_agreement_ignores_review_grades_and_unknown_modes() -> None:
    def j(uuid: str, grade: int, mode: str | None) -> Judgment:
        return Judgment(question_id="q", uuid=uuid, grade=grade, mode=mode)  # type: ignore[arg-type]

    human = [j("a", 0, "blind"), j("b", 2, "blind"), j("c", 1, "review_accepted"), j("d", 2, None)]
    model = [j("a", 0, None), j("b", 0, None), j("c", 1, None), j("d", 2, None)]
    everything = compare(human, model)
    blind = compare(human, model, blind_only=True)
    assert everything.pairs == 4 and everything.raw == 0.75
    assert blind.pairs == 2 and blind.raw == 0.5
    with pytest.raises(ValueError):
        compare([j("a", 0, None)], model, blind_only=True)
