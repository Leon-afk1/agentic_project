from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest

from oabench.catalog import Catalog
from oabench.eval.golden import Question
from oabench.eval.pool import Candidate, load_judgments, save_pool
from oabench.eval.webjudge import JudgingServer, JudgingSession, StaleItem, read_static


def question(qid: str, split: str) -> Question:
    return Question.model_validate(
        {"id": qid, "question": f"question {qid}", "level": "easy", "source": "need"}
        | {"status": "validated", "split": split}
    )


def candidate(qid: str, uuid: str) -> Candidate:
    return Candidate(question_id=qid, uuid=uuid, found_by={"secret-engine": 1})


def make_session(
    tmp_path: Path, catalog: Catalog, split: str | None = None
) -> tuple[JudgingSession, Path, Path]:
    pool, out = tmp_path / "pool.jsonl", tmp_path / "judgments.jsonl"
    save_pool(
        pool,
        [candidate("d1", "schools"), candidate("d1", "rivers"), candidate("a-test", "trap")],
    )
    questions = [question("d1", "dev"), question("a-test", "test")]
    return JudgingSession(pool, out, questions, catalog, split), pool, out


def grade_current(session: JudgingSession, value: int) -> dict[str, Any]:
    item = session.state()["item"]
    return session.grade(item["question_id"], item["uuid"], value)


def test_state_shows_the_record_but_never_who_found_it(tmp_path: Path, catalog: Catalog) -> None:
    session, _, _ = make_session(tmp_path, catalog)
    state = session.state()
    assert state["total"] == 3 and state["graded"] == 0
    assert state["item"]["question_id"] == "d1"  # dev questions come first
    assert state["item"]["title"] and state["item"]["url"].startswith(
        "https://www.datagrandest.fr/"
    )
    assert "secret-engine" not in json.dumps(state)
    assert "found_by" not in json.dumps(state)


def test_the_order_is_stable_between_requests(tmp_path: Path, catalog: Catalog) -> None:
    session, _, _ = make_session(tmp_path, catalog)
    assert session.state()["item"] == session.state()["item"]


def test_grading_saves_a_blind_grade_and_moves_on(tmp_path: Path, catalog: Catalog) -> None:
    session, _, out = make_session(tmp_path, catalog)
    first = session.state()["item"]["uuid"]
    state = grade_current(session, 2)
    saved = load_judgments(out)
    assert [(j.uuid, j.grade, j.mode) for j in saved] == [(first, 2, "blind")]
    assert state["item"]["uuid"] != first
    assert (state["graded"], state["graded_this_session"], state["can_undo"]) == (1, 1, True)
    assert state["item"]["question_graded"] == 1 and state["item"]["question_total"] == 2


def test_a_stale_or_invalid_grade_is_refused_and_nothing_is_written(
    tmp_path: Path, catalog: Catalog
) -> None:
    session, _, out = make_session(tmp_path, catalog)
    item = session.state()["item"]
    with pytest.raises(StaleItem):
        session.grade("d1", "not-the-current-one", 1)
    for bad in (3, -1, True):
        with pytest.raises(ValueError):
            session.grade(item["question_id"], item["uuid"], bad)
    assert load_judgments(out) == []


def test_double_submission_of_the_same_grade_is_refused(tmp_path: Path, catalog: Catalog) -> None:
    session, _, out = make_session(tmp_path, catalog)
    item = session.state()["item"]
    session.grade(item["question_id"], item["uuid"], 1)
    with pytest.raises(StaleItem):
        session.grade(item["question_id"], item["uuid"], 2)
    assert [j.grade for j in load_judgments(out)] == [1]


def test_undo_returns_to_the_record_and_never_touches_older_grades(
    tmp_path: Path, catalog: Catalog
) -> None:
    session, _pool, out = make_session(tmp_path, catalog)
    out.write_text('{"question_id":"d1","uuid":"schools","grade":2}\n', encoding="utf-8")
    current = session.state()["item"]["uuid"]
    grade_current(session, 0)
    state = session.undo()
    assert state["item"]["uuid"] == current
    assert [j.uuid for j in load_judgments(out)] == ["schools"]
    assert session.undo()["can_undo"] is False  # earlier sessions are out of reach
    assert [j.uuid for j in load_judgments(out)] == ["schools"]


def test_skip_leaves_the_record_for_a_later_session(tmp_path: Path, catalog: Catalog) -> None:
    session, _, out = make_session(tmp_path, catalog, split="dev")
    first = session.state()["item"]
    state = session.skip(first["question_id"], first["uuid"])
    assert state["item"]["uuid"] != first["uuid"] and state["skipped"] == 1
    assert load_judgments(out) == []


def test_split_filter_and_end_of_work(tmp_path: Path, catalog: Catalog) -> None:
    session, _, _ = make_session(tmp_path, catalog, split="test")
    assert session.state()["total"] == 1
    assert grade_current(session, 1)["item"] is None


def test_candidates_added_to_the_pool_appear_without_restarting(
    tmp_path: Path, catalog: Catalog
) -> None:
    session, pool, _ = make_session(tmp_path, catalog, split="test")
    grade_current(session, 1)
    save_pool(pool, [candidate("a-test", "trap"), candidate("a-test", "charging")])
    state = session.state()
    assert state["total"] == 2 and state["item"]["uuid"] == "charging"


@pytest.fixture
def server(tmp_path: Path, catalog: Catalog) -> Iterator[tuple[JudgingServer, Path]]:
    session, _, out = make_session(tmp_path, catalog)
    web = JudgingServer(session, 0)
    thread = threading.Thread(target=web.serve_forever, daemon=True)
    thread.start()
    yield web, out
    web.shutdown()
    web.server_close()


def request(
    web: JudgingServer,
    method: str,
    path: str,
    body: Any = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    connection = HTTPConnection("127.0.0.1", web.server_address[1], timeout=10)
    payload = None if body is None else json.dumps(body).encode()
    sent = {"Content-Type": "application/json"} if method == "POST" else {}
    connection.request(method, path, body=payload, headers=sent | (headers or {}))
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result


def test_page_and_assets_are_served_with_security_headers(
    server: tuple[JudgingServer, Path],
) -> None:
    web, _ = server
    for path, marker in (
        ("/", b"<!doctype html>"),
        ("/app.js", b"use strict"),
        ("/style.css", b":root"),
    ):
        status, headers, body = request(web, "GET", path)
        assert status == 200 and marker in body
        assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert request(web, "GET", "/../pyproject.toml")[0] == 404
    assert web.server_address[0] == "127.0.0.1"


def test_grade_over_http(server: tuple[JudgingServer, Path]) -> None:
    web, out = server
    item = json.loads(request(web, "GET", "/api/state")[2])["item"]
    body = {"question_id": item["question_id"], "uuid": item["uuid"], "grade": 2}
    status, _, answer = request(web, "POST", "/api/grade", body)
    assert status == 200 and json.loads(answer)["graded"] == 1
    assert request(web, "POST", "/api/grade", body)[0] == 409
    assert request(web, "POST", "/api/grade", {"uuid": "x"})[0] == 400
    assert len(load_judgments(out)) == 1


def test_requests_from_elsewhere_are_refused(server: tuple[JudgingServer, Path]) -> None:
    web, out = server
    item = json.loads(request(web, "GET", "/api/state")[2])["item"]
    body = {"question_id": item["question_id"], "uuid": item["uuid"], "grade": 2}
    foreign = {"Origin": "https://evil.example"}
    assert request(web, "POST", "/api/grade", body, foreign)[0] == 403
    rebound = {"Host": "evil.example:80"}
    assert request(web, "GET", "/api/state", headers=rebound)[0] == 403
    assert request(web, "POST", "/api/grade", body, rebound)[0] == 403
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    assert request(web, "POST", "/api/grade", body, form)[0] == 415
    assert load_judgments(out) == []


def test_the_page_never_inserts_catalog_text_as_html() -> None:
    script = read_static("app.js").decode("utf-8")
    for dangerous in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert dangerous not in script
