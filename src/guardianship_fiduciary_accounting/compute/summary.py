"""The Summary block.

``beginning + income - disbursements + changes == ending`` — the identity the
whole report is built to satisfy. ``difference`` is the proof: it must be zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal("0")


@dataclass(frozen=True)
class Summary:
    beginning: Decimal
    income: Decimal
    disbursements: Decimal
    changes: Decimal
    total: Decimal
    ending: Decimal
    difference: Decimal

    @property
    def reconciled(self) -> bool:
        return self.difference == ZERO


def build_summary(*, beginning: Decimal, income: Decimal, disbursements: Decimal,
                  changes: Decimal, ending: Decimal) -> Summary:
    """Assemble the Summary and compute the difference (0 when it ties)."""
    total = beginning + income - disbursements + changes
    return Summary(beginning=beginning, income=income, disbursements=disbursements,
                   changes=changes, total=total, ending=ending,
                   difference=total - ending)
