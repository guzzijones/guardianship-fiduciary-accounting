"""Ledger coverage (Phase 5).

The reporting contract is that **no transaction is left undecided**: every row
in scope must carry a decision before a report can be trusted. This is the
check that ``gfa verify`` fails on.
"""
from __future__ import annotations

from typing import Sequence

from ..domain import Transaction
from .result import Check


def check_coverage(unlabeled: Sequence[Transaction]) -> list[Check]:
    """Pass when there are no transactions without a decision."""
    count = len(unlabeled)
    if count == 0:
        return [Check("every transaction in scope is labeled", True)]
    example = unlabeled[0].description
    return [Check(
        "every transaction in scope is labeled", False,
        "%d unlabeled (e.g. %r)" % (count, example))]
