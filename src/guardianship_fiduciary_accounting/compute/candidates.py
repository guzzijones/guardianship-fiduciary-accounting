"""Engine-computed candidate Part IV lines, for the reconciler to confirm.

Reconciling is two jobs: working out *what* the movements are, and judging *which*
of them are real. The first is arithmetic the engine can do exactly; the second is
what a person (or a model) is for. So the engine works out the candidates that are
derivable — an asset with no account of its own gets no calculated line, so its
Part I movement (``ending - beginning``) is the line Part IV must carry by hand —
and the reconciler confirms them rather than inventing a figure (see
:mod:`..llm.reconcile`).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from ..domain import Valuation

ZERO = Decimal("0")

_ACCOUNTLESS_REASON = (
    "an asset with no Part IV line of its own — its change, ending less beginning; "
    "if it was sold, also record the sale price less selling costs")


@dataclass(frozen=True)
class ChangeCandidate:
    """One Part IV line the engine can derive, ready for the reconciler to accept."""

    label: str
    amount: Decimal
    reason: str = _ACCOUNTLESS_REASON


def matching_valuation(name: str, valuations: Sequence[Valuation],
                       ) -> Valuation | None:
    """The Part I asset a name refers to, by case-insensitive substring.

    A disposal's line names the asset ("Real estate sold (the property)") rather than
    linking to it, so its Part I beginning/ending are matched by name. The first
    match wins; a name that matches nothing simply has no Part I values.
    """
    target = name.casefold()
    for valuation in valuations:
        category = valuation.category.casefold()
        if category and (category in target or target in category):
            return valuation
    return None


def candidate_changes(*, valuations: Sequence[Valuation],
                      explained: Sequence[str] = (),
                      ) -> tuple[ChangeCandidate, ...]:
    """Assets Part IV does not yet show, at their Part I movement.

    An asset linked to an account is already handled — an investment gets a
    calculated line, and cash is income/disbursements — so only the accountless ones
    (real estate, say) are candidates. One an existing line already names is left
    out, so the reconciler is never asked to add a line that is already there.
    """
    covered = [text.casefold() for text in explained if text]
    candidates: list[ChangeCandidate] = []
    for valuation in valuations:
        if valuation.account_id is not None:
            continue
        change = valuation.ending - valuation.beginning
        if change == ZERO:
            continue
        name = valuation.category.casefold()
        if any(name in text or text in name for text in covered):
            continue
        candidates.append(ChangeCandidate(label=valuation.category, amount=change))
    return tuple(candidates)


__all__ = ["ChangeCandidate", "candidate_changes", "matching_valuation"]
