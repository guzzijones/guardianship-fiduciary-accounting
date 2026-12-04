"""A proposed reconciliation, for **review** — the model suggests, you decide.

Part IV's *changes* cannot be derived (:mod:`.changes`), and finding them is the
fiddly part of closing a year. This module is the shape of a **proposal**: the
Part IV lines that would explain the movement, plus the problems a model noticed.
Everything here is pure, and every figure is **recomputed in this module** — a
model's arithmetic is never trusted or stored (the "no hard-coded totals"
principle). A proposal is not persisted; the caller records the accepted lines
(`App.apply_reconciliation`) and the engine decides what is true.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Mapping, Sequence

from .parts import ChangeLine
from .reconcile import within_tolerance

ZERO = Decimal("0")

# How many distinct kinds of problem a proposal may name. Kept small on purpose:
# a flag says "look here", and a model that names a dozen kinds is guessing.
PROBLEM_KINDS = (
    "mislabeled-row",            # a row whose income/expense/transfer looks wrong
    "unregistered-counterparty",  # money to an account the registry does not claim
    "missing-change",            # a movement no Part IV line explains
    "unexplained-movement",      # the residual itself, when nothing accounts for it
    "other",
)


class ReconciliationUnavailable(Exception):
    """The model could not be asked, or did not answer — said, not swallowed."""


@dataclass(frozen=True)
class ProposedChange:
    """One Part IV line the model suggests. ``amount`` is already an exact Decimal.

    ``account_id`` is set when the line explains a specific account **instead of**
    the change the engine calculates for it — so the model can propose an
    investment's movement, not only a free amount.
    """

    label: str
    amount: Decimal
    rationale: str = ""
    account_id: str | None = None
    # A disposal's net proceeds (sale price less selling costs), when the line is a
    # sale; ``None`` otherwise.
    sale_price: Decimal | None = None


@dataclass(frozen=True)
class ProposedProblem:
    """Something the model flagged as wrong — informational, never applied.

    ``reference`` is a description substring when the problem points at rows, so
    the screen can offer to show them; it is not a figure.
    """

    kind: str
    detail: str
    reference: str | None = None


@dataclass(frozen=True)
class ReconciliationProposal:
    """What the model proposed, with the totals **this engine** derived.

    ``required`` is the Part IV total that makes the identity tie; ``existing`` is
    what the case already explains. The proposed lines explain some of the rest, and
    :meth:`residual_after` recomputes the residual for whichever subset is accepted —
    the screen calls it as boxes toggle, so the effect is visible before applying.
    """

    required: Decimal
    existing: Decimal
    lines: tuple[ProposedChange, ...] = ()
    problems: tuple[ProposedProblem, ...] = ()
    explanation: str = ""
    provider: str = ""

    def proposed_total(
            self, accepted: Sequence[ProposedChange] | None = None) -> Decimal:
        picked = self.lines if accepted is None else accepted
        return sum((line.amount for line in picked), ZERO)

    def residual_after(
            self, accepted: Sequence[ProposedChange] | None = None) -> Decimal:
        """The remainder once the accepted lines are added to the explained ones."""
        return self.required - self.existing - self.proposed_total(accepted)

    def ties(self, accepted: Sequence[ProposedChange] | None = None) -> bool:
        return within_tolerance(self.residual_after(accepted))


def build_proposal(*, required: Decimal, existing: Decimal,
                   raw_lines: Sequence[object] = (),
                   raw_problems: Sequence[object] = (),
                   explanation: str = "",
                   provider: str = "",
                   account_ids: Mapping[str, str] | None = None,
                   ) -> ReconciliationProposal:
    """Validate a model reply into a proposal, or refuse it by name.

    A line needs a non-empty label and a finite amount; a problem needs a detail.
    A reply with neither is refused rather than shown as an empty dialog. A line
    that names an account must name one of ``account_ids`` — a keyed look-up the
    caller builds from the case — because a link to no account is not a link.
    """
    known = dict(account_ids or {})
    lines = tuple(_change(item, index, known)
                  for index, item in enumerate(raw_lines, start=1))
    problems = tuple(_problem(item, index)
                     for index, item in enumerate(raw_problems, start=1))
    if not lines and not problems:
        raise ValueError("the model proposed nothing: no changes and no problems")
    return ReconciliationProposal(
        required=required, existing=existing, lines=lines, problems=problems,
        explanation=str(explanation or "").strip(), provider=provider)


def change_lines(accepted: Sequence[ProposedChange]) -> list[ChangeLine]:
    """The accepted proposed lines as the Part IV :class:`ChangeLine` type."""
    return [ChangeLine(line.label, line.amount, account_id=line.account_id,
                       sale_price=line.sale_price)
            for line in accepted]


def _change(item: object, index: int,
            account_ids: Mapping[str, str]) -> ProposedChange:
    if not isinstance(item, dict):
        raise ValueError("proposed change %d must be a mapping" % index)
    label = str(item.get("label") or "").strip()
    if not label:
        raise ValueError("proposed change %d needs a non-empty label" % index)
    return ProposedChange(label=label, amount=_amount(item.get("amount"), index),
                          rationale=str(item.get("rationale") or "").strip(),
                          account_id=_account(item, index, account_ids),
                          sale_price=_sale_price(item.get("sale_price"), index))


def _account(item: Mapping[str, object], index: int,
             account_ids: Mapping[str, str]) -> str | None:
    """The account a line explains, resolved through the caller's look-up."""
    named = str(item.get("account_id") or item.get("account") or "").strip()
    if not named:
        return None
    resolved = account_ids.get(named) or account_ids.get(named.casefold())
    if resolved is None:
        raise ValueError(
            "proposed change %d explains account %r, which is not one of this "
            "case's accounts" % (index, named))
    return resolved


def _problem(item: object, index: int) -> ProposedProblem:
    if not isinstance(item, dict):
        raise ValueError("problem %d must be a mapping" % index)
    detail = str(item.get("detail") or "").strip()
    if not detail:
        raise ValueError("problem %d needs a detail — it is what was found" % index)
    kind = str(item.get("kind") or "other").strip() or "other"
    if kind not in PROBLEM_KINDS:
        # A kind the screen cannot name is still worth showing: keep it, but say so.
        kind = "other"
    reference = item.get("reference")
    return ProposedProblem(kind=kind, detail=detail,
                           reference=(str(reference).strip() or None
                                      if reference else None))


def _sale_price(value: object, index: int) -> Decimal | None:
    """A disposal's net proceeds, or ``None`` — a line that is not a sale has none."""
    if value is None or str(value).strip() == "":
        return None
    return _amount(value, index)


def _amount(value: object, index: int) -> Decimal:
    if value is None:
        return ZERO
    text = str(value).strip()
    # Accept what a model might paste as well as a JSON number: ``$1,234.50``,
    # ``(26.99)`` and a bare ``-15000``. The parse is still exact — never a float.
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = text.replace(",", "").replace("$", "").strip()
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("proposed change %d has amount %r, which is not a number"
                         % (index, value)) from exc
    if not amount.is_finite():
        raise ValueError("proposed change %d has amount %r, which is not finite"
                         % (index, value))
    return -amount if negative else amount


__all__ = [
    "PROBLEM_KINDS", "ProposedChange", "ProposedProblem", "ReconciliationProposal",
    "ReconciliationUnavailable", "build_proposal", "change_lines",
]
