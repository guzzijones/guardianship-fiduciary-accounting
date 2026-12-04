"""Reconciliation and the Part IV balancing residual (Phase 3).

The report must satisfy one identity::

    beginning + income - disbursements + changes == ending

``changes`` is the Part IV total. The *required* changes are therefore
``ending - beginning - income + disbursements``. Part IV lists the changes we
can explain (asset sales, external transfers in, market moves) and carries the
difference as a visible **residual** — a statement-date/rounding artefact that is
surfaced, not hidden, and must stay within :data:`RESIDUAL_TOLERANCE`.
"""
from __future__ import annotations

from decimal import Decimal

# Statement dates and the reporting period do not line up exactly (the period
# ends 9/16; statements are dated 9/10 and 9/30), and figures are rounded to
# cents. The un-explained remainder must stay small — this is the ceiling.
RESIDUAL_TOLERANCE = Decimal("100.00")

# Money is shown and compared to the cent: a stored value may carry float noise
# from the statement it came off (the reference workbook's ``24.45000000001``).
CENTS = Decimal("0.01")

ZERO = Decimal("0")


def required_changes(*, beginning: Decimal, ending: Decimal, income: Decimal,
                     disbursements: Decimal) -> Decimal:
    """The Part IV total that makes the Summary tie: ``end - beg - inc + disb``."""
    return ending - beginning - income + disbursements


def residual(*, beginning: Decimal, ending: Decimal, income: Decimal,
             disbursements: Decimal, explained_changes: Decimal) -> Decimal:
    """The unmatched remainder: required changes minus the explained ones."""
    return (required_changes(beginning=beginning, ending=ending, income=income,
                             disbursements=disbursements)
            - explained_changes)


def within_tolerance(value: Decimal, tolerance: Decimal = RESIDUAL_TOLERANCE) -> bool:
    """Whether the residual is small enough to accept."""
    return abs(value) <= tolerance
