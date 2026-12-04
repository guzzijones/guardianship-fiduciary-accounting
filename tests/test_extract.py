"""Tests for the model **reading the rows** — the prose path (D20).

A table is read by the engine once the model names the columns
(``test_extract_table``); a PDF's text has no table, so the model has to supply
the rows. This is that path: what it parses, how it chunks, when it retries, and
when it refuses.

Every test runs against a stub model, so the suite never needs a network — what is
under test is the engine's behaviour *around* a model.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.domain import Account, AccountKind
from guardianship_fiduciary_accounting.ingest.extract import (DEFAULT_CHUNK_LINES,
                                                             ExtractionRefused,
                                                             RemoteEndpointRefused,
                                                             StatementExtractor,
                                                             parse_amount,
                                                             parse_date,
                                                             read_with_retries)
from guardianship_fiduciary_accounting.ingest.extract_check import check_extraction
from guardianship_fiduciary_accounting.ingest.text import StatementText
from model_stub import StubModel, reply

ACCOUNT = Account(id="a", label="Vanguard Brokerage", 
                  kind=AccountKind.BROKERAGE, institution="Vanguard")


def prose(*lines: str) -> StatementText:
    """A statement with no table in it — a PDF's extracted text."""
    return StatementText(path="statement.pdf", lines=tuple(lines),
                         structured=False)


PAGE = prose("# page 1", "Interest paid 0.29", "KOHLS #1043 -88.10")
PAGE_REPLY = reply(
    rows=[(2, "2026-01-02", "Interest", "0.29"),
          (3, "2026-01-03", "KOHLS #1043", "-88.10")])


# --------------------------------------------------------------------------- #
# what a reply becomes
# --------------------------------------------------------------------------- #
def test_a_clean_read_becomes_rows() -> None:
    proposal = StatementExtractor(StubModel(PAGE_REPLY)).extract(PAGE, ACCOUNT)
    assert [row.amount for row in proposal.rows] == [Decimal("0.29"),
                                                     Decimal("-88.10")]
    assert proposal.rows[0].date == date(2026, 1, 2)
    assert proposal.rows[0].description == "Interest"
    assert all(check.ok for check in check_extraction(proposal))


def test_the_line_numbers_survive_to_the_proposal() -> None:
    proposal = StatementExtractor(StubModel(PAGE_REPLY)).extract(PAGE, ACCOUNT)
    assert [row.line for row in proposal.rows] == [2, 3]


@pytest.mark.parametrize("written,expected", [
    ("10.00", "10.00"),
    ("1,234.50", "1234.50"),
    ("$1,234.50", "1234.50"),
    ("-26.99", "-26.99"),
    ("(26.99)", "-26.99"),
    (" 12 ", "12"),
    ("+3.5", "3.5"),
    ("0", "0"),
    ("", None),
    ("n/a", None),
    (None, None),
])
def test_amounts_are_parsed_exactly_or_refused(written, expected) -> None:
    got = parse_amount(written)
    assert got == (Decimal(expected) if expected is not None else None)


def test_a_float_amount_does_not_lose_its_cents() -> None:
    # A model that answers with a JSON number instead of a string must still give
    # an exact decimal — a cent lost here is a cent lost in a court filing.
    assert parse_amount(0.29) == Decimal("0.29")
    assert parse_amount(-1234.5) == Decimal("-1234.5")


@pytest.mark.parametrize("written,expected", [
    ("2026-01-02", date(2026, 1, 2)),
    ("1/2/2026", date(2026, 1, 2)),
    ("01/02/2026", date(2026, 1, 2)),
    ("2026/01/02", date(2026, 1, 2)),
    ("2-Jan-2026", date(2026, 1, 2)),
    ("Jan 2, 2026", date(2026, 1, 2)),
])
def test_dates_are_read_in_the_spellings_statements_use(written, expected) -> None:
    assert parse_date(written) == expected


def test_an_unreadable_date_refuses_the_import() -> None:
    bad = reply(rows=[(2, "the second of January", "Interest", "0.29")])
    with pytest.raises(ValueError):
        StatementExtractor(StubModel(bad)).extract(PAGE, ACCOUNT)


def test_an_unreadable_amount_refuses_rather_than_guesses() -> None:
    bad = reply(rows=[(2, "2026-01-02", "Interest", "about ten")])
    with pytest.raises(ValueError) as exc:
        StatementExtractor(StubModel(bad)).extract(PAGE, ACCOUNT)
    assert "amount" in str(exc.value)


# --------------------------------------------------------------------------- #
# chunking
# --------------------------------------------------------------------------- #
def test_a_long_statement_is_read_in_ranges() -> None:
    statement = prose(*["2026-01-%02d 1.00" % day for day in range(1, 26)])

    class Ranged(StubModel):
        """Answers each request with the lines it was actually asked about."""

        def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
            self.calls.append(list(messages))
            asked = _lines_asked(messages[-1]["content"])
            return reply(rows=[(number, "2026-01-02", "d", "1.00")
                               for number in asked])

    model = Ranged()
    proposal = StatementExtractor(model, chunk_lines=10).extract(statement, ACCOUNT)

    assert len(model.calls) == 3                        # 25 lines / 10
    assert [row.line for row in proposal.rows] == list(range(1, 26))
    assert all(check.ok for check in check_extraction(proposal))


def test_a_prose_statement_gets_no_context_line_withheld() -> None:
    proposal = StatementExtractor(StubModel(PAGE_REPLY)).extract(PAGE, ACCOUNT)
    assert proposal.context_lines == ()


def test_the_default_range_is_small_enough_for_a_hosted_model() -> None:
    # Measured: ~40 rows is what fits inside the default request timeout.
    assert DEFAULT_CHUNK_LINES <= 60


def _lines_asked(prompt: str) -> list[int]:
    """The line numbers a chunk's prompt actually contains."""
    return [int(line.split("\t", 1)[0]) for line in prompt.splitlines()
            if "\t" in line and line.split("\t", 1)[0].isdigit()]


# --------------------------------------------------------------------------- #
# retries, splitting, and refusal
# --------------------------------------------------------------------------- #
def test_a_read_that_misses_a_row_is_handed_back_with_the_complaint() -> None:
    # The statement states both ends of the balance but the read leaves money
    # unexplained — the model is told by how much.
    statement = prose("# page 1", "Opening 100.00", "Interest 10.00",
                      "Closing 200.00")
    short = reply(rows=[(2, "2026-01-02", "Interest", "10.00")],
                  opening="100.00", closing="200.00")
    fixed = reply(rows=[(2, "2026-01-02", "Interest", "100.00")],
                  opening="100.00", closing="200.00")
    model = StubModel(short, fixed)

    proposal = read_with_retries(StatementExtractor(model), statement, ACCOUNT,
                                attempts=3)

    assert len(model.calls) == 2
    assert "rejected" in model.calls[1][-1]["content"]
    assert "reconcile" in model.calls[1][-1]["content"]
    assert all(check.ok for check in check_extraction(proposal))


def test_a_read_that_never_passes_is_refused() -> None:
    statement = prose("# page 1", "Opening 100.00", "Interest 10.00",
                      "Closing 200.00")
    short = reply(rows=[(2, "2026-01-02", "Interest", "10.00")],
                  opening="100.00", closing="200.00")
    with pytest.raises(ExtractionRefused) as exc:
        read_with_retries(StatementExtractor(StubModel(short, short, short)),
                          statement, ACCOUNT, attempts=3)
    assert any(not check.ok for check in exc.value.checks)


def test_a_timeout_splits_the_range_instead_of_failing() -> None:
    # A range too big for the endpoint's patience shrinks; the reading is fine.
    statement = prose(*["2026-01-%02d 1.00" % day for day in range(1, 41)])

    class Slow(StubModel):
        def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
            self.calls.append(list(messages))
            asked = _lines_asked(messages[-1]["content"])
            if len(asked) > 10:
                raise TimeoutError("the read operation timed out")
            return reply(rows=[(number, "2026-01-02", "d", "1.00")
                               for number in asked])

    proposal = StatementExtractor(Slow(), chunk_lines=40).extract(statement, ACCOUNT)
    assert [row.line for row in proposal.rows] == list(range(1, 41))
    assert all(check.ok for check in check_extraction(proposal))


def test_a_broken_endpoint_is_not_split_forever() -> None:
    class Dead(StubModel):
        def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
            self.calls.append(list(messages))
            raise TimeoutError("the read operation timed out")

    with pytest.raises(ExtractionRefused):
        read_with_retries(StatementExtractor(Dead()), PAGE, ACCOUNT, attempts=1)


def test_a_malformed_reply_splits_rather_than_failing() -> None:
    import json

    statement = prose(*["2026-01-%02d 1.00" % day for day in range(1, 21)])

    class Truncating(StubModel):
        def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
            self.calls.append(list(messages))
            asked = _lines_asked(messages[-1]["content"])
            if len(asked) > 10:
                raise json.JSONDecodeError("Expecting ',' delimiter", "", 4031)
            return reply(rows=[(number, "2026-01-02", "d", "1.00")
                               for number in asked])

    proposal = StatementExtractor(Truncating(), chunk_lines=20).extract(statement,
                                                                       ACCOUNT)
    assert [row.line for row in proposal.rows] == list(range(1, 21))


# --------------------------------------------------------------------------- #
# where the statement is allowed to go
# --------------------------------------------------------------------------- #
def test_a_remote_endpoint_is_refused_without_an_opt_in() -> None:
    # A statement's *contents* leave the machine, unlike a redacted shape, so it
    # takes a deliberate choice.
    with pytest.raises(RemoteEndpointRefused):
        StatementExtractor(StubModel(PAGE_REPLY, local=False)).extract(PAGE, ACCOUNT)


def test_a_remote_endpoint_is_allowed_when_asked_for() -> None:
    model = StubModel(PAGE_REPLY, local=False)
    proposal = StatementExtractor(model, allow_remote=True).extract(PAGE, ACCOUNT)
    assert len(proposal.rows) == 2
    assert proposal.endpoint == "stub@localhost"


def test_a_local_endpoint_needs_no_opt_in() -> None:
    proposal = StatementExtractor(StubModel(PAGE_REPLY)).extract(PAGE, ACCOUNT)
    assert len(proposal.rows) == 2
