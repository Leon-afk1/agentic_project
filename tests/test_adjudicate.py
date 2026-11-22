from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from oabench.catalog import Catalog
from oabench.eval.adjudicate import (
    adjudicate,
    find_disagreements,
    shown_grades,
    summarize,
)
from oabench.eval.golden import Question
from oabench.eval.pool import Judgment, load_judgments


def j(qid: str, uuid: str, grade: int) -> Judgment:
    return Judgment(question_id=qid, uuid=uuid, grade=grade)  # type: ignore[arg-type]


def questions() -> list[Question]:
    return [
        Question.model_validate(
            {
                "id": "q1",
                "question": "écoles",
                "level": "easy",
                "source": "need",
                "status": "validated",
            }
        )
    ]


def scripted(*answers: str) -> Callable[[str], str]:
    remaining = list(answers)
    return lambda _prompt: remaining.pop(0)


FIRST = [j("q1", "schools", 2), j("q1", "rivers", 0), j("q1", "trap", 2), j("q1", "charging", 1)]
SECOND = [j("q1", "schools", 2), j("q1", "rivers", 1), j("q1", "trap", 0), j("q9", "x", 0)]


def test_only_pairs_graded_by_both_with_different_grades_are_disagreements() -> None:
    items = find_disagreements(FIRST, SECOND)
    assert [(i.uuid, i.first, i.second) for i in items] == [("rivers", 0, 1), ("trap", 2, 0)]


def test_shown_order_is_stable_and_hides_who_gave_which_grade() -> None:
    items = find_disagreements(FIRST, SECOND)
    assert [shown_grades(i) for i in items] == [shown_grades(i) for i in items]
    # Over many pairs the first annotator's grade is shown first about half the time.
    many = [find_disagreements([j("q", f"u{n}", 2)], [j("q", f"u{n}", 0)])[0] for n in range(200)]
    first_shown = sum(shown_grades(i) == (i.first, i.second) for i in many)
    assert 60 < first_shown < 140


def test_agreed_pairs_are_copied_and_disagreements_are_settled_by_the_adjudicator(
    tmp_path: Path, catalog: Catalog
) -> None:
    out = tmp_path / "final.jsonl"
    shown: list[str] = []
    settled = adjudicate(
        FIRST, SECOND, out, questions(), catalog, ask=scripted("1", "2"), show=shown.append
    )
    final = {(x.uuid): x.grade for x in load_judgments(out)}
    assert settled == 2
    assert final == {
        "schools": 2,
        "rivers": 1,
        "trap": 2,
    }  # "charging" and "x" were not graded by both
    text = "\n".join(shown)
    assert "EARLIER GRADES" in text and "2 disagreement(s)" in text
    assert "annotator" not in text.lower() and "model" not in text.lower()


def test_adjudicator_may_choose_a_grade_that_neither_annotator_gave(
    tmp_path: Path, catalog: Catalog
) -> None:
    out = tmp_path / "final.jsonl"
    adjudicate(
        FIRST, SECOND, out, questions(), catalog, ask=scripted("2", "1"), show=lambda _l: None
    )
    outcome = summarize(FIRST, SECOND, load_judgments(out))
    assert (outcome.sided_first, outcome.sided_second, outcome.neither) == (0, 0, 2)
    assert find_disagreements(FIRST, SECOND)[0].second == 1  # rivers: grades 0 and 1, final 2


def test_resume_does_not_ask_again_and_quit_saves_progress(
    tmp_path: Path, catalog: Catalog
) -> None:
    out = tmp_path / "final.jsonl"
    adjudicate(
        FIRST, SECOND, out, questions(), catalog, ask=scripted("1", "q"), show=lambda _l: None
    )
    assert len(load_judgments(out)) == 2  # the agreed pair and one settled
    asked: list[str] = []

    def second_session(prompt: str) -> str:
        asked.append(prompt)
        return "0"

    adjudicate(FIRST, SECOND, out, questions(), catalog, ask=second_session, show=lambda _l: None)
    assert len(asked) == 1  # only the pair left over
    assert len(load_judgments(out)) == 3


def test_undo_and_skip(tmp_path: Path, catalog: Catalog) -> None:
    out = tmp_path / "final.jsonl"
    shown: list[str] = []
    adjudicate(
        FIRST, SECOND, out, questions(), catalog,
        ask=scripted("u", "1", "u", "2", "0"), show=shown.append,
    )  # fmt: skip
    assert any("nothing to undo" in line for line in shown)
    assert {x.uuid: x.grade for x in load_judgments(out)}["rivers"] == 2


def test_summary_counts_which_side_the_final_grade_followed() -> None:
    final = [j("q1", "rivers", 0), j("q1", "trap", 0)]
    outcome = summarize(FIRST, SECOND, final)
    assert outcome.disagreements == 2
    assert (outcome.sided_first, outcome.sided_second, outcome.neither, outcome.unsettled) == (
        1,
        1,
        0,
        0,
    )
    assert summarize(FIRST, SECOND, []).unsettled == 2
