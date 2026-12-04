"""A model that answers from a script, so no test ever touches a network.

Importable helper, not a test module — pytest collects ``test_*.py`` only. Shared
by the extractor tests, the application's import tests, and the golden 2026 run.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

READINGS = Path(__file__).resolve().parent / "fixtures" / "readings"

# The table prompt states the file's line count ("The table has 573 line(s)."), and
# that is what a recorded reading is matched on.
_LINE_COUNT = re.compile(r"The table has (\d+) line")


class StubModel:
    """A model client that replays canned replies and records what it was asked.

    ``local`` decides whether the engine treats the endpoint as being on this
    machine, which is what gates sending a statement's contents to it.
    """

    def __init__(self, *replies, local: bool = True) -> None:
        self.replies = list(replies)
        self.calls: list[list[dict[str, str]]] = []
        self.is_local = local
        self.endpoint = "stub@localhost"

    def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
        self.calls.append(list(messages))
        reply = self.replies.pop(0) if self.replies else {}
        if isinstance(reply, BaseException):
            raise reply
        return reply


def reply(rows=(), skips=(), *, opening=None, closing=None, notes=None):
    """A model reply in the shape the extraction prompt asks for.

    ``rows`` are ``(line, date, description, amount)`` tuples and ``skips`` are
    ``(line, reason)`` pairs.
    """
    return {
        "transactions": [
            {"line": line, "date": day, "description": description,
             "amount": amount}
            for line, day, description, amount in rows],
        "skipped": [{"line": line, "reason": reason} for line, reason in skips],
        "opening_balance": opening,
        "closing_balance": closing,
        "notes": notes,
    }


def recorded(name: str) -> dict:
    """A column mapping a **real** model gave for a real 2026 statement.

    These were produced by a live run against ``../guardianship2026/`` and are kept
    in ``tests/fixtures/readings/`` so the suite can exercise the whole path — file
    in, gate, ledger — without a network. The fixture is named after the statement.
    """
    return json.loads((READINGS / ("%s.json" % name)).read_text(encoding="utf-8"))


def readings_for(*paths: str) -> dict[int, dict]:
    """Recorded readings for these statements, keyed by the line count each has.

    Building the key from the statement itself keeps the pairing explicit: the
    caller says which file it is about to read, and a mismatch shows up as a loud
    failure rather than a statement read with someone else's columns.
    """
    from guardianship_fiduciary_accounting.ingest.text import read_statement

    return {read_statement(path).count: recorded(Path(path).stem)
            for path in paths}


class RecordedModel:
    """Answers with those recorded readings, matched on the table's line count.

    Matching on the line count rather than on call order means a test that drifts —
    a file renamed, a fixture swapped — fails loudly instead of quietly reading the
    wrong statement.
    """

    def __init__(self, readings: dict[int, dict], *, local: bool = True) -> None:
        self.readings = dict(readings)
        self.calls: list[list[dict[str, str]]] = []
        self.is_local = local
        self.endpoint = "recorded@localhost"

    def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
        self.calls.append(list(messages))
        prompt = messages[-1]["content"]
        match = _LINE_COUNT.search(prompt)
        if match is None:
            raise AssertionError("a recorded reading was asked for something that "
                                 "is not a table: %r" % prompt[:200])
        count = int(match.group(1))
        if count not in self.readings:
            raise AssertionError(
                "no recorded reading for a statement of %d line(s); recorded: %s"
                % (count, sorted(self.readings)))
        return self.readings[count]
