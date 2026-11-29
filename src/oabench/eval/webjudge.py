"""A local web page to grade pooled candidates, easier on the eyes than the terminal.

Same protocol as `oabench golden judge`: the annotator sees the question and the
record (title, producer, dates, formats, description, link), never which engine
found it nor another annotator's grade. Every grade is saved at once, with the
mode "blind".

The server is for one person on one machine: it listens on 127.0.0.1 only, checks
the Host and Origin headers (so that another web page cannot send grades), and
serves catalog text as data that the page inserts as plain text, never as HTML.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Sequence
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import quote

from oabench.catalog import Catalog
from oabench.eval.golden import Question
from oabench.eval.pool import (
    Candidate,
    Grade,
    Judgment,
    load_judgments,
    load_pool,
    save_judgments,
)

PORTAL_PAGE = "https://www.datagrandest.fr/datahub/dataset/"
MAX_BODY_BYTES = 4096
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

Key = tuple[str, str]  # (question id, record uuid)


class StaleItem(ValueError):
    """The grade refers to another record than the one currently shown."""


def display_order(candidate: Candidate) -> str:
    """A shuffle that carries no hint about ranks and does not move between requests."""
    raw = f"{candidate.question_id}|{candidate.uuid}".encode()
    return hashlib.sha256(raw).hexdigest()


class JudgingSession:
    """State of a grading session. The files are read again at every step, so that
    candidates added to the pool appear without restarting."""

    def __init__(
        self,
        pool_path: Path,
        judgments_path: Path,
        questions: Sequence[Question],
        catalog: Catalog,
        split: str | None = None,
    ) -> None:
        self._pool_path = pool_path
        self._judgments_path = judgments_path
        self._questions = {q.id: q for q in questions if split is None or q.split == split}
        self._catalog = catalog
        self.split = split
        self._skipped: set[Key] = set()
        self._history: list[Key] = []  # grades given in this session, for undo
        self._lock = threading.Lock()

    def _candidates(self) -> list[Candidate]:
        pool = [c for c in load_pool(self._pool_path) if c.question_id in self._questions]

        def order(c: Candidate) -> tuple[int, str, str]:
            # Dev questions first, then question by question.
            is_dev = self._questions[c.question_id].split == "dev"
            return (0 if is_dev else 1, c.question_id, display_order(c))

        return sorted(pool, key=order)

    def state(self) -> dict[str, Any]:
        with self._lock:
            return self._state()

    def _state(self) -> dict[str, Any]:
        candidates = self._candidates()
        judged = {(j.question_id, j.uuid) for j in load_judgments(self._judgments_path)}
        pending = [
            c
            for c in candidates
            if (c.question_id, c.uuid) not in judged
            and (c.question_id, c.uuid) not in self._skipped
        ]
        graded = sum((c.question_id, c.uuid) in judged for c in candidates)
        item = None
        if pending:
            current = pending[0]
            same = [c for c in candidates if c.question_id == current.question_id]
            item = self._card(current)
            item["question_total"] = len(same)
            item["question_graded"] = sum((c.question_id, c.uuid) in judged for c in same)
        return {
            "split": self.split,
            "total": len(candidates),
            "graded": graded,
            "skipped": len(self._skipped),
            "graded_this_session": len(self._history),
            "can_undo": bool(self._history),
            "item": item,
        }

    def _card(self, candidate: Candidate) -> dict[str, Any]:
        """What the annotator sees. `found_by` is deliberately left out."""
        dataset = self._catalog.get(candidate.uuid)
        card: dict[str, Any] = {
            "question_id": candidate.question_id,
            "question": self._questions[candidate.question_id].question,
            "uuid": candidate.uuid,
            "url": PORTAL_PAGE + quote(candidate.uuid, safe=""),
            "title": "(fiche absente de l'extraction)",
            "organizations": [],
            "dates": [],
            "formats": [],
            "description": "",
        }
        if dataset is not None:
            card.update(
                title=dataset.title,
                organizations=dataset.organizations[:3],
                dates=[f"{kind} {value[:10]}" for kind, value in dataset.resource_dates.items()],
                formats=dataset.formats[:5],
                description=dataset.abstract,
            )
        return card

    def _require_current(self, question_id: str, uuid: str) -> None:
        item = self._state()["item"]
        if item is None or (item["question_id"], item["uuid"]) != (question_id, uuid):
            raise StaleItem("this record is no longer the current one")

    def grade(self, question_id: str, uuid: str, grade: int) -> dict[str, Any]:
        if grade not in (0, 1, 2) or isinstance(grade, bool):
            raise ValueError("grade must be 0, 1 or 2")
        with self._lock:
            self._require_current(question_id, uuid)
            value: Grade = 2 if grade == 2 else 1 if grade == 1 else 0
            judgments = load_judgments(self._judgments_path)
            judgments.append(
                Judgment(question_id=question_id, uuid=uuid, grade=value, mode="blind")
            )
            save_judgments(self._judgments_path, judgments)
            self._history.append((question_id, uuid))
            return self._state()

    def skip(self, question_id: str, uuid: str) -> dict[str, Any]:
        with self._lock:
            self._require_current(question_id, uuid)
            self._skipped.add((question_id, uuid))
            return self._state()

    def undo(self) -> dict[str, Any]:
        with self._lock:
            if self._history:
                key = self._history.pop()
                judgments = load_judgments(self._judgments_path)
                kept = [j for j in judgments if (j.question_id, j.uuid) != key]
                save_judgments(self._judgments_path, kept)
            return self._state()


def read_static(name: str) -> bytes:
    return (resources.files("oabench.eval") / "web" / name).read_bytes()


class JudgingServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, session: JudgingSession, port: int) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.session = session
        actual = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{actual}", f"localhost:{actual}"}
        self.url = f"http://127.0.0.1:{actual}/"


class Handler(BaseHTTPRequestHandler):
    server: JudgingServer

    def log_message(self, format: str, *args: Any) -> None:
        return None  # one line per click would drown the terminal

    def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: HTTPStatus, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _host_allowed(self) -> bool:
        # Refuses a foreign domain that resolves to 127.0.0.1 (DNS rebinding).
        return self.headers.get("Host", "") in self.server.allowed_hosts

    def do_GET(self) -> None:
        if not self._host_allowed():
            self._json(HTTPStatus.FORBIDDEN, {"error": "unknown host"})
        elif self.path == "/api/state":
            self._json(HTTPStatus.OK, self.server.session.state())
        elif self.path in STATIC:
            name, content_type = STATIC[self.path]
            self._send(HTTPStatus.OK, read_static(name), content_type)
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        origin = self.headers.get("Origin")
        allowed_origins = {f"http://{host}" for host in self.server.allowed_hosts}
        if not self._host_allowed() or (origin is not None and origin not in allowed_origins):
            self._json(HTTPStatus.FORBIDDEN, {"error": "refused"})
            return
        # A cross-site form cannot send this content type without a preflight.
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "JSON expected"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= MAX_BODY_BYTES:
                raise ValueError("bad length")
            body = json.loads(self.rfile.read(length) or b"{}")
            session = self.server.session
            if self.path == "/api/grade":
                state = session.grade(str(body["question_id"]), str(body["uuid"]), body["grade"])
            elif self.path == "/api/skip":
                state = session.skip(str(body["question_id"]), str(body["uuid"]))
            elif self.path == "/api/undo":
                state = session.undo()
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
        except StaleItem as exc:
            self._json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
        else:
            self._json(HTTPStatus.OK, state)
