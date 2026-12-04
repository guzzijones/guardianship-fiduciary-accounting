"""The case's workflow as data: which steps are done, and what comes next.

The application *is* a checklist (D22), so the workflow is a **value**, not a
screen. :func:`checklist` turns what is stored into the steps and each one's
state; the screen is only a rendering of it. Keeping the rules here — pure, over
domain objects — means the dependencies (the thing a command line cannot express,
D19) are unit-tested without a terminal.

Two things this deliberately is not:

* **Not a proof.** ``DONE`` means "there is enough here to move on", never "this
  is correct". Correctness is :mod:`verify`'s job, recomputed independently, and
  nothing here stands in for it.
* **Not a gate that traps.** A step that cannot proceed is ``BLOCKED`` and says
  which step it is waiting on; a step that is incomplete but workable is
  ``PARTIAL``, and you may carry on.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Sequence

from .categorize.accounts import extract_last4
from .categorize.fingerprint import fingerprint_for
from .compute import CENTS, RESIDUAL_TOLERANCE, within_tolerance
from .domain import Account, Liability, Period, Transaction, Valuation

ZERO = Decimal("0")

# The steps, in the order they must be done. A step's ``key`` is what the screen
# and the tests agree on; its title is what the user reads.
STEP_PERIOD = "period"
STEP_ACCOUNTS = "accounts"
STEP_ASSETS = "assets"
STEP_LIABILITIES = "liabilities"
STEP_STATEMENTS = "statements"
STEP_RECORDS = "records"
STEP_LABELS = "labels"
STEP_CHANGES = "changes"
STEP_RECONCILE = "reconcile"
STEP_REPORT = "report"
STEP_RENDER = "render"

TITLES = {
    STEP_PERIOD: "Case & period",
    STEP_ACCOUNTS: "Accounts",
    STEP_ASSETS: "Assets",
    # Part II sits beside Assets because it is the other section that comes off a
    # statement rather than the ledger — and because "none" has to be *said*.
    STEP_LIABILITIES: "Liabilities (Part II)",
    STEP_STATEMENTS: "Statements imported",
    STEP_RECORDS: "Records",
    # The step's table is one row per **shape**, not per transaction — one label
    # covers every row of its shape — so the title says so before you get there.
    STEP_LABELS: "Labels, by shape",
    STEP_CHANGES: "Part IV changes",
    # The identity the whole report exists to satisfy, presented on its own — and
    # the last thing to do before filing, because filing requires it to tie.
    STEP_RECONCILE: "Summary reconciliation",
    STEP_REPORT: "Report filed",
    STEP_RENDER: "Report rendered",
}

ORDER = (STEP_PERIOD, STEP_ACCOUNTS, STEP_ASSETS, STEP_LIABILITIES,
         STEP_STATEMENTS, STEP_RECORDS, STEP_LABELS, STEP_CHANGES, STEP_RECONCILE,
         STEP_REPORT, STEP_RENDER)


class State(str, Enum):
    """How far along a step is. Only ``BLOCKED`` prevents work."""

    BLOCKED = "blocked"
    TODO = "todo"
    PARTIAL = "partial"
    DONE = "done"


# A step lets the next one start once it is done — or *partly* done, because
# ``PARTIAL`` means "workable, carry on", not "stop". Only a step that is
# ``BLOCKED`` or untouched (``TODO``) holds anything back.
PROCEEDS = frozenset({State.DONE, State.PARTIAL})


@dataclass(frozen=True)
class Step:
    """One step of the case: its state, and one line saying why."""

    key: str
    title: str
    state: State
    detail: str
    # How far through, when the step counts something (labels decided, assets
    # valued). Zero of zero when it does not.
    done: int = 0
    total: int = 0
    # The step that must finish first, when this one is blocked.
    blocked_by: str | None = None


@dataclass(frozen=True)
class Facts:
    """Everything the checklist is derived from — stored state, no queries.

    Deliberately plain domain objects: a test can build these directly, so the
    checklist's rules are exercised without a database or a terminal.
    """

    periods: Sequence[Period] = ()
    accounts: Sequence[Account] = ()
    valuations: Sequence[Valuation] = ()
    # Part II's stated debts, and the date the filer confirmed there are none. Both
    # together are the section's answer; either alone is half of one.
    liabilities: Sequence[Liability] = ()
    liabilities_reviewed_at: datetime | None = None
    transactions: Sequence[Transaction] = ()
    # The transactions still lacking a decision; `verify` is what fails on them.
    unlabeled: Sequence[Transaction] = ()
    # Part IV lines entered — they come off a per-case document, not the database.
    changes: int = 0
    filed: bool = False
    # When the snapshot on file was filed. The checklist names *which* one, not just
    # that one exists, so "filed" is a fact you can read back (D-filing feedback).
    filed_at: datetime | None = None
    reconciled: bool | None = None
    residual: Decimal | None = None
    rendered: bool = False


# --------------------------------------------------------------------------- #
# linking a Part I value to the account it belongs to
# --------------------------------------------------------------------------- #
def unregistered_destinations(accounts: Sequence[Account],
                              transactions: Sequence[Transaction]) -> list[str]:
    """The account numbers the statements name that no registered account claims.

    The registry *is* the estate, so a destination nobody claims is money leaving
    it — which makes this the counterparty of the old ownership field, and worth
    showing where the accounts are. Only numbers that are actually *named* are
    listed: a memo with no account number at all (a Zelle to a person) cannot be
    resolved either way, and belongs to the payment it is.
    """
    claimed = {account.number_last4 for account in accounts if account.number_last4}
    unclaimed = {last4 for last4 in (extract_last4(tx.description)
                                     for tx in transactions)
                 if last4 and last4 not in claimed}
    return sorted(unclaimed)


def value_for(account: Account, valuations: Sequence[Valuation],
              ) -> Valuation | None:
    """The Part I value that is this account's, if it has one."""
    for valuation in valuations:
        if _belongs_to(account, valuation):
            return valuation
    return None


def _belongs_to(account: Account, valuation: Valuation) -> bool:
    """Whether a Part I value is this account's.

    The link is **explicit** (``account_id``) whenever it was set — an import
    that read a closing balance sets it, and so does the application when it
    enters a value for a named account.

    Otherwise the category is all there is, and the match must be a *literal*
    mention: the account's last four, its label, or its product name. Not fuzzy —
    a guess here is how a value ends up filed under the wrong asset, which is the
    silent failure the whole engine exists to avoid.
    """
    if valuation.account_id is not None:
        return valuation.account_id == account.id
    category = valuation.category.casefold()
    for token in (account.number_last4, account.label, account.name):
        if token and token.casefold() in category:
            return True
    return False


def unowned_assets(accounts: Sequence[Account],
                   valuations: Sequence[Valuation]) -> list[Valuation]:
    """The Part I values that belong to **no** registered account.

    A house, a vehicle, a valuation — an asset the report lists that is not an
    account. The Assets step's mark tracks the **registry** (every account valued),
    so one of these is an optional extra and never moves the mark; this is how the
    line can say how many there are without the number disagreeing with the mark.
    """
    owned = list(accounts)
    return [v for v in valuations if not any(_belongs_to(a, v) for a in owned)]


def _assets_line(valued: int, held: int, others: int) -> str:
    """The Assets step's line: accounts valued (the mark), then the optional extras."""
    line = "%d of %d accounts valued" % (valued, held)
    if others:
        line += " · %d other asset%s (optional)" % (others, "" if others == 1 else "s")
    return line


def _filed_line(facts: Facts) -> str:
    """The report step's done line: which snapshot, and that it reconciles."""
    if facts.filed_at is None:
        return "filed and reconciles"
    return "filed %s · reconciles" % facts.filed_at.date().isoformat()


def _liabilities_line(count: int, total: Decimal) -> str:
    """The Part II step's done line: how many debts, and what they come to."""
    return "%d %s · total %s" % (count,
                                 "liability" if count == 1 else "liabilities",
                                 format(total.quantize(CENTS), ",.2f"))


# --------------------------------------------------------------------------- #
# the checklist
# --------------------------------------------------------------------------- #
def shape_count(facts: Facts) -> int:
    """How many distinct **shapes** the rows make — the size of the review list.

    A label is keyed to a shape (see :mod:`.categorize.fingerprint`), so one label
    covers every row of its shape: this is how many labels there are to review,
    however many transactions they cover. Rows on an account that is not registered
    are left out — no account, no kind, so no shape.
    """
    accounts = {account.id: account for account in facts.accounts}
    return len({fingerprint_for(accounts[tx.account_id], tx)
                for tx in facts.transactions if tx.account_id in accounts})


def _labels_line(labels: int, decided: int, rows: int) -> str:
    """The labels step's line: the review list's size, then how much is decided.

    Both numbers, because each hides the other: the labels say how long the list is,
    the rows say how much of the ledger stands behind it.
    """
    def counted(count: int, noun: str) -> str:
        return "%d %s%s" % (count, noun, "" if count == 1 else "s")

    return "%s · %d of %s decided" % (counted(labels, "label"), decided,
                                      counted(rows, "row"))


def checklist(facts: Facts) -> tuple[Step, ...]:
    """Derive every step, in order, from the facts."""
    steps: list[Step] = []

    def reached(key: str) -> bool:
        """Whether `key` has been reached — the gate for what follows."""
        return any(step.key == key and step.state in PROCEEDS for step in steps)

    def blocked(key: str, by: str) -> Step:
        return Step(key, TITLES[key], State.BLOCKED,
                    "waiting on %s" % TITLES[by].lower(), blocked_by=by)

    # 1. the case itself ---------------------------------------------------
    if not facts.periods:
        steps.append(Step(STEP_PERIOD, TITLES[STEP_PERIOD], State.TODO,
                          "no case yet"))
    else:
        period = facts.periods[-1]
        steps.append(Step(STEP_PERIOD, TITLES[STEP_PERIOD], State.DONE,
                          "%s · %s to %s" % (period.case_number, period.start_date,
                                             period.end_date)))

    # 2. the accounts ------------------------------------------------------
    # Every registered account is the ward's, so the registry *is* the estate —
    # which makes it the thing that decides whether a transfer stayed inside it.
    # A destination nobody claims is money leaving, so it is worth naming here.
    strangers = unregistered_destinations(facts.accounts, facts.transactions)
    if not reached(STEP_PERIOD):
        steps.append(blocked(STEP_ACCOUNTS, STEP_PERIOD))
    elif not facts.accounts:
        steps.append(Step(STEP_ACCOUNTS, TITLES[STEP_ACCOUNTS], State.TODO,
                          "no accounts registered"))
    else:
        # Said, not enforced: a destination you chose not to register is money
        # leaving the estate, which is a legitimate answer. A destination you
        # *forgot* shows up as a residual the wrong size, at the report step.
        detail = "%d registered" % len(facts.accounts)
        if strangers:
            detail += (" · money leaving to %s (not registered)"
                       % ", ".join(strangers))
        steps.append(Step(STEP_ACCOUNTS, TITLES[STEP_ACCOUNTS], State.DONE,
                          detail))

    # 3. the assets --------------------------------------------------------
    # Part I of the report. Every registered account is one of the ward's, so each
    # needs the figure it stood at at each end; a house or a vehicle is entered
    # without an account and simply is not counted here.
    owned = list(facts.accounts)
    valued = [account for account in owned
              if value_for(account, facts.valuations) is not None]
    others = len(unowned_assets(owned, facts.valuations))
    if not reached(STEP_ACCOUNTS):
        steps.append(blocked(STEP_ASSETS, STEP_ACCOUNTS))
    elif not facts.valuations:
        steps.append(Step(STEP_ASSETS, TITLES[STEP_ASSETS], State.TODO,
                          "no beginning/ending values yet"))
    elif len(valued) < len(owned):
        steps.append(Step(STEP_ASSETS, TITLES[STEP_ASSETS], State.PARTIAL,
                          _assets_line(len(valued), len(owned), others),
                          done=len(valued), total=len(owned)))
    else:
        steps.append(Step(STEP_ASSETS, TITLES[STEP_ASSETS], State.DONE,
                          _assets_line(len(valued), len(owned), others),
                          done=len(valued), total=len(owned)))

    # 3b. Part II — the debts, or a confirmed "none" ----------------------
    # Advisory in the report (indebtedness is stated, never deducted) but not
    # optional: Part II is a claim to the court, and a zero nobody was asked about is
    # what this step exists to prevent. It never gates the pipeline — a case with no
    # liabilities must still flow — so filing is where an unanswered section is
    # refused.
    if not reached(STEP_PERIOD):
        steps.append(blocked(STEP_LIABILITIES, STEP_PERIOD))
    elif facts.liabilities:
        steps.append(Step(
            STEP_LIABILITIES, TITLES[STEP_LIABILITIES], State.DONE,
            _liabilities_line(len(facts.liabilities),
                              sum((item.balance for item in facts.liabilities), ZERO))))
    elif facts.liabilities_reviewed_at is not None:
        steps.append(Step(
            STEP_LIABILITIES, TITLES[STEP_LIABILITIES], State.DONE,
            "none reported — confirmed %s"
            % facts.liabilities_reviewed_at.date().isoformat()))
    else:
        steps.append(Step(
            STEP_LIABILITIES, TITLES[STEP_LIABILITIES], State.TODO,
            "no liabilities recorded — add them, or confirm there are none"))

    # 4. the statements ----------------------------------------------------
    with_rows = {tx.account_id for tx in facts.transactions}
    silent = [account for account in owned if account.id not in with_rows]
    if not reached(STEP_ASSETS):
        steps.append(blocked(STEP_STATEMENTS, STEP_ASSETS))
    elif not facts.transactions:
        steps.append(Step(STEP_STATEMENTS, TITLES[STEP_STATEMENTS], State.TODO,
                          "no statement imported yet"))
    else:
        # An account with no rows is not an error — a retirement account carries a
        # balance and no activity this year — so this is said, not enforced.
        detail = "%d rows across %d accounts" % (len(facts.transactions),
                                                len(with_rows))
        if silent:
            detail += " — nothing yet for %s" % _names(silent)
        steps.append(Step(STEP_STATEMENTS, TITLES[STEP_STATEMENTS], State.DONE,
                          detail))

    # 5. the records themselves --------------------------------------------
    # A *place*, not a task. It is where a wrong row is found and fixed — the wrong
    # account, the wrong date, a duplicate — before the rows are labeled, because a
    # row's description is part of the shape a label is keyed to. Its mark is done as
    # soon as there is something to look at: there is nothing to complete here, and a
    # step that could never be ticked would be worse than one that is ready.
    # There are rows whenever this step is reachable at all — the statements step is
    # done exactly when it imported some — so there is no "empty" state to handle.
    touched = len({tx.account_id for tx in facts.transactions})
    if not reached(STEP_STATEMENTS):
        steps.append(blocked(STEP_RECORDS, STEP_STATEMENTS))
    else:
        steps.append(Step(STEP_RECORDS, TITLES[STEP_RECORDS], State.DONE,
                          "%d rows in %d account%s"
                          % (len(facts.transactions), touched,
                             "" if touched == 1 else "s")))

    # 6. the labels --------------------------------------------------------
    # This step's list is one row per **shape**, so its line carries both numbers:
    # how many labels there are to review, and how many rows they cover. The row
    # count alone read as if the list were one row per transaction; the label count
    # alone hides how much of the ledger is still undecided.
    total = len(facts.transactions)
    decided = total - len(facts.unlabeled)
    labels = shape_count(facts)
    if not reached(STEP_RECORDS):
        steps.append(blocked(STEP_LABELS, STEP_RECORDS))
    elif not total:
        steps.append(Step(STEP_LABELS, TITLES[STEP_LABELS], State.TODO,
                          "no rows to label"))
    elif facts.unlabeled:
        steps.append(Step(STEP_LABELS, TITLES[STEP_LABELS], State.PARTIAL,
                          _labels_line(labels, decided, total),
                          done=decided, total=total))
    else:
        steps.append(Step(STEP_LABELS, TITLES[STEP_LABELS], State.DONE,
                          _labels_line(labels, decided, total),
                          done=decided, total=total))

    # 7. Part IV's changes -------------------------------------------------
    # Advisory, and so it never blocks the report: a case may legitimately have
    # none — every change may be calculated from Part I. It is a place to add the
    # lines the ledger cannot show, and the Summary step is what judges the result.
    if not reached(STEP_LABELS):
        steps.append(blocked(STEP_CHANGES, STEP_LABELS))
    elif facts.changes:
        steps.append(Step(STEP_CHANGES, TITLES[STEP_CHANGES], State.DONE,
                          "%d line%s%s" % (facts.changes,
                                           "" if facts.changes == 1 else "s",
                                           _residual(facts))))
    elif facts.residual is not None and not within_tolerance(facts.residual):
        steps.append(Step(
            STEP_CHANGES, TITLES[STEP_CHANGES], State.PARTIAL,
            "none entered — the residual %s still needs explaining, in a line here "
            "or in the reconciliation" % facts.residual.quantize(CENTS)))
    else:
        steps.append(Step(
            STEP_CHANGES, TITLES[STEP_CHANGES], State.DONE,
            "none entered — every change is calculated, and the residual is small"))

    # 8. the Summary, reconciled -------------------------------------------
    # The identity the whole report is built to satisfy, presented on its own:
    # beginning + income - disbursements + changes must reach ending. This is the
    # gate before filing, so its mark is the real one — not "filed", which is a
    # thing that happened, but "ties", which is a thing that is true.
    if not reached(STEP_LABELS):
        steps.append(blocked(STEP_RECONCILE, STEP_LABELS))
    elif facts.residual is None:
        steps.append(Step(STEP_RECONCILE, TITLES[STEP_RECONCILE], State.TODO,
                          "nothing to reconcile yet"))
    elif within_tolerance(facts.residual):
        steps.append(Step(STEP_RECONCILE, TITLES[STEP_RECONCILE], State.DONE,
                          "ties — residual %s is within %s"
                          % (facts.residual.quantize(CENTS), RESIDUAL_TOLERANCE)))
    else:
        steps.append(Step(
            STEP_RECONCILE, TITLES[STEP_RECONCILE], State.PARTIAL,
            "does not tie — residual %s is outside %s (%.2f); explain it with a "
            "reconciliation"
            % (facts.residual.quantize(CENTS), RESIDUAL_TOLERANCE,
               abs(facts.residual))))

    # 9. the report --------------------------------------------------------
    # Filing requires the Summary to tie (A6): a snapshot that does not reconcile
    # is not a filed report, it is a draft. So this step waits on the one above and
    # says so, rather than storing a figure the court would read as true.
    if not _finished(steps, STEP_RECONCILE):
        steps.append(blocked(STEP_REPORT, STEP_RECONCILE))
    elif not facts.filed:
        steps.append(Step(STEP_REPORT, TITLES[STEP_REPORT], State.TODO,
                          "not filed yet"))
    elif facts.reconciled:
        steps.append(Step(STEP_REPORT, TITLES[STEP_REPORT], State.DONE,
                          _filed_line(facts)))
    else:
        steps.append(Step(STEP_REPORT, TITLES[STEP_REPORT], State.PARTIAL,
                          "filed, but it does not reconcile%s" % _residual(facts)))

    # 10. the artifacts ----------------------------------------------------
    if not reached(STEP_REPORT):
        steps.append(blocked(STEP_RENDER, STEP_REPORT))
    elif facts.rendered:
        steps.append(Step(STEP_RENDER, TITLES[STEP_RENDER], State.DONE,
                          "workbook and document written"))
    else:
        steps.append(Step(STEP_RENDER, TITLES[STEP_RENDER], State.TODO,
                          "not rendered yet"))

    return tuple(steps)


def _finished(steps: Sequence[Step], key: str) -> bool:
    """Whether ``key`` has been reached and is **done** — not merely workable."""
    return any(step.key == key and step.state is State.DONE for step in steps)


def next_step(steps: Sequence[Step]) -> Step | None:
    """The first step that is not finished — what the application offers first."""
    for step in steps:
        if step.state is not State.DONE:
            return step
    return None


def progress(steps: Sequence[Step]) -> tuple[int, int]:
    """How many steps are finished, of how many there are."""
    return sum(1 for step in steps if step.state is State.DONE), len(steps)


def _names(accounts: Sequence[Account]) -> str:
    return ", ".join(account.label for account in accounts)


def _residual(facts: Facts) -> str:
    """A display suffix for the residual — quantised, because it is a float."""
    if facts.residual is None:
        return ""
    return " · residual %s" % facts.residual.quantize(CENTS)


__all__ = [
    "Facts", "ORDER", "State", "Step", "TITLES", "checklist", "next_step",
    "progress", "unowned_assets", "unregistered_destinations", "value_for",
    "STEP_PERIOD", "STEP_ACCOUNTS", "STEP_ASSETS", "STEP_LIABILITIES",
    "STEP_STATEMENTS", "STEP_RECORDS", "STEP_LABELS", "STEP_CHANGES",
    "STEP_RECONCILE", "STEP_REPORT", "STEP_RENDER",
]
