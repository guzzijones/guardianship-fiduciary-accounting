"""The gate on a statement a model read (D20).

The model proposes; the engine decides. Nothing reaches the ledger until these
checks pass, and a failure is handed back to the model (a bounded number of
times) — the model is never the judge of its own reading.

The checks, in the order they can fail:

1. **Every line is accounted for.** Where the statement's lines are records (a
   CSV or a spreadsheet) each line must appear exactly once, either as a
   transaction or as an explicit skip with a reason. This is the check that stops
   a model quietly dropping the row it could not read — which is exactly how a
   disbursement disappears from a report.
2. **Every cited line exists.** A citation outside the file is a fabrication.
3. **No line is claimed twice.** A row counted twice counts its money twice.
4. **The rows reconcile with the statement's own balance**, when it states both an
   opening and a closing figure: opening plus the rows must come to the closing,
   to the cent. Only the model's *reading* is used here — never its arithmetic.

A prose statement (a PDF's text) has no records to count, so check 1 cannot apply
and the balance reconcile carries the weight instead.

This module deliberately does not import :mod:`.extract`: it reads the proposal
structurally, so the two can be tested apart and neither depends on the other.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Sequence

from ..verify import Check

# Money agrees to the cent; a statement's own figures are rounded to cents.
CENT = Decimal("0.01")


def check_extraction(proposal: Any) -> list[Check]:
    """Every check on one proposal. A failure means the import is not accepted."""
    checks: list[Check] = []
    statement = proposal.statement
    withheld = set(getattr(proposal, "context_lines", ()) or ())
    cited = _cited_lines(proposal, withheld)

    checks.append(_coverage(proposal, cited, withheld))
    checks.append(_in_range(proposal, cited))
    checks.append(_no_duplicates(proposal, cited))
    checks.append(_no_problems(proposal))
    checks.append(_has_content(proposal))
    checks.append(_reconciles(proposal))
    return checks


# --------------------------------------------------------------------------- #
# the individual checks
# --------------------------------------------------------------------------- #
def _cited_lines(proposal: Any, withheld: set[int]) -> dict[int, int]:
    """How many times each line number was claimed, by either kind of claim.

    Lines the engine withheld as context are left out: the model was never asked
    about them, so it neither owes an account of them nor is entitled to claim one.
    """
    counts: dict[int, int] = {}
    for row in proposal.rows:
        if row.line is not None and row.line not in withheld:
            counts[row.line] = counts.get(row.line, 0) + 1
    for skip in proposal.skipped:
        if skip.line is not None and skip.line not in withheld:
            counts[skip.line] = counts.get(skip.line, 0) + 1
    return counts


def _coverage(proposal: Any, cited: dict[int, int], withheld: set[int]) -> Check:
    """Every line of a structured statement must be a row or an explained skip."""
    statement = proposal.statement
    if not statement.structured:
        return Check("every line of the statement is accounted for", True,
                     "not applicable — this file has no countable records")
    missing = [number for number in range(1, statement.count + 1)
               if number not in cited and number not in withheld]
    if not missing:
        return Check("every line of the statement is accounted for", True)
    return Check(
        "every line of the statement is accounted for", False,
        "%d line(s) neither read nor explained, first at line %d (%r)"
        % (len(missing), missing[0], _line_text(statement, missing[0])))


def _in_range(proposal: Any, cited: dict[int, int]) -> Check:
    """A line number the statement does not have is an invented citation."""
    statement = proposal.statement
    outside = sorted(number for number in cited
                     if number < 1 or number > statement.count)
    if not outside:
        return Check("every cited line exists in the statement", True)
    return Check("every cited line exists in the statement", False,
                 "line %d cited but the statement has %d line(s)"
                 % (outside[0], statement.count))


def _no_duplicates(proposal: Any, cited: dict[int, int]) -> Check:
    """A line read twice is money counted twice."""
    twice = sorted(number for number, count in cited.items() if count > 1)
    if not twice:
        return Check("no line is read twice", True)
    return Check("no line is read twice", False,
                 "line %d is both a row and a skip, or claimed twice" % twice[0])


def _no_problems(proposal: Any) -> Check:
    """A table's every data line must have read under the mapping the model gave.

    This is where a *wrong column* shows itself. The engine applies the mapping to
    all of the rows, so if the model named a column that is not the date or not the
    amount, lines stop parsing — and this says which line, so the reply to hand
    back is a correction rather than a shrug.
    """
    problems = tuple(getattr(proposal, "problems", ()) or ())
    if not problems:
        return Check("every data line was read under the column mapping", True)
    return Check(
        "every data line was read under the column mapping", False,
        "%d line(s) could not be read; first: %s" % (len(problems), problems[0]))


def _has_content(proposal: Any) -> Check:
    """A statement must yield transactions or a balance — an empty read is a
    failure, not a statement with no activity."""
    if proposal.rows or proposal.closing_balance is not None:
        return Check("the statement yielded transactions or a balance", True)
    return Check("the statement yielded transactions or a balance", False,
                 "neither a transaction nor a closing balance was found")


def _reconciles(proposal: Any) -> Check:
    """Opening plus the rows must be the closing balance the statement states.

    Only checked when the statement gives both ends. The model's arithmetic is
    never used; the sum is the engine's own, over amounts the engine parsed.
    """
    opening = proposal.opening_balance
    closing = proposal.closing_balance
    if opening is None or closing is None:
        return Check("the transactions reconcile with the stated balance", True,
                     "not applicable — the statement does not state both ends")
    moved = sum((row.amount for row in proposal.rows), Decimal("0"))
    difference = closing - (opening + moved)
    if abs(difference) <= CENT:
        return Check("the transactions reconcile with the stated balance", True)
    return Check(
        "the transactions reconcile with the stated balance", False,
        "opening %s plus %d row(s) comes to %s, but the statement closes at %s "
        "(out by %s)" % (opening, len(proposal.rows), opening + moved, closing,
                         difference))


# --------------------------------------------------------------------------- #
# reporting a failure back to the model
# --------------------------------------------------------------------------- #
def failure_text(checks: Sequence[Check]) -> str:
    """The failed checks as text to hand straight back to the model."""
    failed = [check for check in checks if not check.ok]
    if not failed:
        return ""
    return "\n".join("- %s: %s" % (check.name, check.detail) if check.detail
                     else "- %s" % check.name
                     for check in failed)


def _line_text(statement: Any, number: int) -> str:
    """The statement's own text for a line, trimmed, for an error message."""
    if 1 <= number <= statement.count:
        return statement.lines[number - 1][:120]
    return ""


__all__ = ["check_extraction", "failure_text"]
