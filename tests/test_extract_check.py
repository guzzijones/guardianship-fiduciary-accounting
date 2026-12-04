"""Tests for the gate on a statement a model read (D20).

The gate is the whole reason a model is allowed near the ledger, so these tests
are about what it *refuses*, not only what it accepts.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from guardianship_fiduciary_accounting.ingest.extract import (ExtractedRow,
                                                             ExtractionProposal,
                                                             SkippedLine)
from guardianship_fiduciary_accounting.ingest.extract_check import (
    check_extraction, failure_text)
from guardianship_fiduciary_accounting.ingest.text import StatementText


def statement(lines, *, structured: bool = True) -> StatementText:
    return StatementText(path="s.csv", lines=tuple(lines), structured=structured)


def row(line, amount="1.00", description="d") -> ExtractedRow:
    return ExtractedRow(line=line, date=date(2026, 1, 2), description=description,
                        amount=Decimal(amount))


def skip(line, reason="column header") -> SkippedLine:
    return SkippedLine(line=line, reason=reason)


def proposal(*, lines=("Date,Amount", "2026-01-02,1.00"), structured=True,
             rows=(), skipped=(), opening=None, closing=None) -> ExtractionProposal:
    return ExtractionProposal(
        path="s.csv", statement=statement(lines, structured=structured),
        rows=tuple(rows), skipped=tuple(skipped),
        opening_balance=opening, closing_balance=closing)


def named(checks, name):
    return next(check for check in checks if check.name == name)


COVERAGE = "every line of the statement is accounted for"
IN_RANGE = "every cited line exists in the statement"
TWICE = "no line is read twice"
CONTENT = "the statement yielded transactions or a balance"
RECONCILES = "the transactions reconcile with the stated balance"


# --------------------------------------------------------------------------- #
# every line accounted for
# --------------------------------------------------------------------------- #
def test_a_line_read_and_a_line_explained_pass() -> None:
    checks = check_extraction(proposal(
        rows=[row(2)], skipped=[skip(1)]))
    assert named(checks, COVERAGE).ok
    assert all(check.ok for check in checks)


def test_a_line_that_is_neither_read_nor_explained_is_refused() -> None:
    # This is the failure that matters: a dropped row is a dropped disbursement.
    checks = check_extraction(proposal(
        lines=("Date,Amount", "2026-01-02,1.00", "2026-01-03,2.00"),
        rows=[row(2)], skipped=[skip(1)]))
    check = named(checks, COVERAGE)
    assert not check.ok
    assert "line 3" in check.detail
    assert "2026-01-03" in check.detail            # the text, to show the user


def test_an_explained_line_with_no_reason_does_not_count() -> None:
    # A skip with an empty reason is dropped when the reply is parsed, so the line
    # reads as unaccounted for — which is the honest result.
    checks = check_extraction(proposal(
        lines=("Date,Amount", "2026-01-02,1.00", "2026-01-03,2.00"),
        rows=[row(2)], skipped=[]))
    assert not named(checks, COVERAGE).ok


def test_a_prose_statement_is_exempt_from_line_accounting() -> None:
    checks = check_extraction(proposal(
        lines=("# page 1", "Interest paid 0.29"), structured=False,
        rows=[ExtractedRow(line=None, date=date(2026, 1, 2), description="x",
                           amount=Decimal("1"))]))
    assert named(checks, COVERAGE).ok
    assert "not applicable" in named(checks, COVERAGE).detail


# --------------------------------------------------------------------------- #
# citations
# --------------------------------------------------------------------------- #
def test_a_cited_line_the_statement_does_not_have_is_refused() -> None:
    checks = check_extraction(proposal(rows=[row(2)], skipped=[skip(1), skip(9)]))
    check = named(checks, IN_RANGE)
    assert not check.ok and "line 9" in check.detail


def test_a_line_read_twice_is_refused() -> None:
    # A row and a skip for the same line, or the same line twice: either way the
    # money is counted twice.
    checks = check_extraction(proposal(rows=[row(2), row(2)], skipped=[skip(1)]))
    assert not named(checks, TWICE).ok


# --------------------------------------------------------------------------- #
# content and the balance
# --------------------------------------------------------------------------- #
def test_an_empty_read_is_refused() -> None:
    checks = check_extraction(proposal(rows=[row(2)], skipped=[skip(1)]))
    assert named(checks, CONTENT).ok

    empty = check_extraction(proposal(lines=("Date,Amount",), structured=True))
    assert not named(empty, CONTENT).ok


def test_a_balance_only_statement_is_content() -> None:
    # A retirement balances export carries no activity, only a closing figure.
    checks = check_extraction(proposal(lines=("Account,Balance", "IRA,101690.65"),
                                       closing=Decimal("101690.65")))
    assert named(checks, CONTENT).ok


def test_the_rows_must_reconcile_with_the_stated_balance() -> None:
    checks = check_extraction(proposal(
        lines=("Date,Amount", "Opening,100.00", "2026-01-02,10.00",
               "2026-01-03,-5.00", "Closing,105.00"),
        rows=[row(2, "10.00"), row(3, "-5.00")],
        skipped=[skip(1), skip(4, "the closing balance")],
        opening=Decimal("100.00"), closing=Decimal("105.00")))
    assert named(checks, RECONCILES).ok


def test_a_statement_that_does_not_add_up_is_refused() -> None:
    checks = check_extraction(proposal(
        lines=("Date,Amount", "Opening,100.00", "2026-01-02,10.00", "Closing,200.00"),
        rows=[row(2, "10.00")], skipped=[skip(1), skip(3, "the closing balance")],
        opening=Decimal("100.00"), closing=Decimal("200.00")))
    check = named(checks, RECONCILES)
    assert not check.ok
    assert "110" in check.detail and "200" in check.detail


def test_the_balance_check_needs_both_ends() -> None:
    # Most exports state neither, so this must not fire spuriously.
    assert named(check_extraction(proposal(
        rows=[row(2)], skipped=[skip(1)])), RECONCILES).ok
    assert named(check_extraction(proposal(
        rows=[row(2)], skipped=[skip(1)], closing=Decimal("9"))), RECONCILES).ok


def test_a_zero_balance_is_a_balance_not_a_missing_one() -> None:
    checks = check_extraction(proposal(
        lines=("Date,Amount", "Opening,0.00", "Closing,0.00"),
        skipped=[skip(1), skip(2)], opening=Decimal("0.00"),
        closing=Decimal("0.00")))
    assert named(checks, CONTENT).ok
    assert named(checks, RECONCILES).ok


# --------------------------------------------------------------------------- #
# reporting a failure back to the model
# --------------------------------------------------------------------------- #
def test_failure_text_lists_only_what_failed() -> None:
    checks = check_extraction(proposal(
        lines=("Date,Amount", "2026-01-02,1.00", "2026-01-03,2.00"),
        rows=[row(2)], skipped=[skip(1)]))
    text = failure_text(checks)
    assert COVERAGE in text
    assert IN_RANGE not in text


def test_failure_text_of_a_clean_proposal_is_empty() -> None:
    assert failure_text(check_extraction(proposal(rows=[row(2)], skipped=[skip(1)]))) == ""
