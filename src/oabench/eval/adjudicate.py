"""Settling disagreements between two annotators, one pair at a time.

Pairs on which both annotators gave the same grade are copied as they are. For
the others, the adjudicator sees the record and the two earlier grades, in a
shuffled order and without being told whose grade is whose, so that neither
annotator's authority weighs on the decision. The adjudicator then types the
final grade, which may differ from both.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from oabench.catalog import Catalog
from oabench.eval.golden import Question
from oabench.eval.pool import Judgment, card, load_judgments, save_judgments

HELP = "[0/1/2] final grade   [m] show more   [u] undo   [s] skip   [q] save and quit"


@dataclass(frozen=True)
class Disagreement:
    question_id: str
    uuid: str
    first: int
    second: int


def find_disagreements(first: Sequence[Judgment], second: Sequence[Judgment]) -> list[Disagreement]:
    """Pairs graded by both annotators with different grades, in the order of `first`."""
    other = {(j.question_id, j.uuid): j.grade for j in second}
    return [
        Disagreement(j.question_id, j.uuid, j.grade, other[(j.question_id, j.uuid)])
        for j in first
        if (j.question_id, j.uuid) in other and other[(j.question_id, j.uuid)] != j.grade
    ]


def shown_grades(item: Disagreement) -> tuple[int, int]:
    """The two grades in an order that depends on the pair but not on who gave them."""
    order = random.Random(f"{item.question_id}|{item.uuid}").random() < 0.5
    return (item.first, item.second) if order else (item.second, item.first)


def adjudicate(
    first: Sequence[Judgment],
    second: Sequence[Judgment],
    out_path: Path,
    questions: Sequence[Question],
    catalog: Catalog,
    *,
    ask: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
) -> int:
    """Fill `out_path` with a final grade for every pair graded by both annotators.

    Resumable: pairs already present in `out_path` are not asked again.
    Returns the number of disagreements settled in this session.
    """
    final = load_judgments(out_path)
    second_list = list(second)
    done = {(j.question_id, j.uuid) for j in final}
    other = {(j.question_id, j.uuid) for j in second}
    for judgment in first:
        key = (judgment.question_id, judgment.uuid)
        if key in other and key not in done and judgment in second_list:
            final.append(judgment)
            done.add(key)
    save_judgments(out_path, final)

    queue = [d for d in find_disagreements(first, second) if (d.question_id, d.uuid) not in done]
    text = {q.id: q.question for q in questions}
    show(f"{len(queue)} disagreement(s) to settle. {HELP}")
    settled = 0
    position = 0
    while position < len(queue):
        item = queue[position]
        a, b = shown_grades(item)
        question_text = text.get(item.question_id, "")
        show(f"\n[{item.question_id}] {question_text}   ({position + 1}/{len(queue)})")
        show(card(catalog, item.uuid, 400))
        show(f"  EARLIER GRADES  {a} and {b}  (0 = no, 1 = partly, 2 = yes)")
        answer = ask("> ").strip().lower()
        if answer in ("0", "1", "2"):
            final.append(
                Judgment(
                    question_id=item.question_id,
                    uuid=item.uuid,
                    grade=int(answer),  # type: ignore[arg-type]
                    mode="adjudicated",
                )
            )
            save_judgments(out_path, final)
            settled += 1
            position += 1
        elif answer == "m":
            show(card(catalog, item.uuid, 3000))
        elif answer == "u":
            if (
                position > 0
                and final
                and (final[-1].question_id, final[-1].uuid)
                == (
                    queue[position - 1].question_id,
                    queue[position - 1].uuid,
                )
            ):
                final.pop()
                save_judgments(out_path, final)
                settled -= 1
                position -= 1
            else:
                show("  nothing to undo in this session")
        elif answer == "s":
            position += 1
        elif answer == "q":
            break
        else:
            show(HELP)
    show(f"{settled} settled, saved to {out_path}")
    return settled


@dataclass(frozen=True)
class Outcome:
    disagreements: int
    sided_first: int
    sided_second: int
    neither: int
    unsettled: int


def summarize(
    first: Sequence[Judgment], second: Sequence[Judgment], final: Sequence[Judgment]
) -> Outcome:
    """After adjudication: how often did the final grade follow each annotator?"""
    settled = {(j.question_id, j.uuid): j.grade for j in final}
    sided_first = sided_second = neither = unsettled = 0
    items = find_disagreements(first, second)
    for item in items:
        grade = settled.get((item.question_id, item.uuid))
        if grade is None:
            unsettled += 1
        elif grade == item.first:
            sided_first += 1
        elif grade == item.second:
            sided_second += 1
        else:
            neither += 1
    return Outcome(len(items), sided_first, sided_second, neither, unsettled)
