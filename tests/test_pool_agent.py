from __future__ import annotations

from oabench.eval.pool import Candidate, add_cited


def test_cited_records_are_added_and_known_candidates_only_gain_a_rank() -> None:
    existing = [Candidate(question_id="q1", uuid="a", found_by={"bm25": 3})]
    pool = add_cited(existing, {"q1": ["new", "a"], "q2": ["z"]}, "agent_v3")
    by_key = {(c.question_id, c.uuid): c.found_by for c in pool}
    assert by_key == {
        ("q1", "a"): {"bm25": 3, "agent_v3": 2},
        ("q1", "new"): {"agent_v3": 1},
        ("q2", "z"): {"agent_v3": 1},
    }
    assert existing[0].found_by == {"bm25": 3, "agent_v3": 2}  # merged in place, nothing lost


def test_only_the_top_of_the_ranking_is_added() -> None:
    pool = add_cited([], {"q": [f"u{i}" for i in range(9)]}, "agent", depth=5)
    assert [c.uuid for c in pool] == ["u0", "u1", "u2", "u3", "u4"]


def test_an_abstention_adds_nothing() -> None:
    assert add_cited([], {"q": []}, "agent") == []
