"""The categorization service — the shared core behind ``gfa`` and any UI.

Labels are **live**: :meth:`CategorizationService.categorize` writes a decision
for every transaction shape it sees, with no approval gate. You can edit any
label afterwards with :meth:`edit`.

The determinism contract still holds:

* a transaction's *fingerprint* is looked up in the decision store;
* an existing decision is never recomputed (replay is deterministic), so edits
  are never clobbered by a re-run;
* on a miss the providers run **in order**. A provider is authoritative only when
  it is confident enough (``escalate_below``); the last provider is the backstop.
  So ``[rules, llm]`` means "rules label the easy rows, the model gets the tail".
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Sequence

from ..domain import (Account, AccountKind, AuditEntry, Categorization, Decision,
                      IncomeClass, Provenance, Transaction, TxType)
from ..settings import DEFAULT_ESCALATE_BELOW, LOW_CONFIDENCE
from .accounts import extract_last4
from .fingerprint import fingerprint_for
from .provider import CategorizationProvider, TxContext

# The orders a label list can be shown in.
#
# ``SORT_SHAKIEST`` is the default, and the reviewing order: the least confident
# labels first, because that is where a mistake is most likely hiding.
SORT_SHAKIEST = "shakiest"
# ``SORT_MOST_ROWS`` is the *working* order: the shapes covering the most rows
# first. A shape is what one edit changes, so the top of this list is where one
# edit moves the most of the year.
SORT_MOST_ROWS = "most-rows"
SORTS = (SORT_SHAKIEST, SORT_MOST_ROWS)


@dataclass
class RunSummary:
    """What one labeling *run* did.

    ``low_confidence`` counts **rows this run just labeled** whose label is below
    the marker — not how many labels are below it now. Those differ: a second run
    labels nothing new, so it reports 0 while the shaky labels are still there. Ask
    ``App.counts()`` for the standing figure, which is what the screen's shaky
    filter shows.
    """

    scanned: int = 0
    known: int = 0
    labeled: int = 0
    low_confidence: int = 0


@dataclass(frozen=True)
class LabelItem:
    """A label plus a little context about the transactions it covers.

    ``occurrences`` is the whole point of reviewing by **shape** rather than by row:
    it is how many rows this one label covers, so it says how much an edit here
    changes. ``account_kind`` is the shape's first field — the kind, not the
    account, because two accounts of a kind share shapes (see ``fingerprint``).
    """

    fingerprint: str
    categorization: Categorization
    occurrences: int
    total_amount: Decimal
    sample_description: str
    edited_by: str | None = None
    account_kind: AccountKind | None = None


def _confidence_of(item: LabelItem) -> float:
    """The confidence to sort by. ``None`` ranks as ``0`` — the shakiest.

    A label with no confidence at all is the least trustworthy thing in the list,
    not a value to be skipped, so it sorts to the top where it will be looked at.
    """
    confidence = item.categorization.confidence
    return confidence if confidence is not None else 0.0


def _apply_overrides(cat: Categorization, overrides: dict[str, Any] | None) -> Categorization:
    if not overrides:
        return cat
    changes: dict[str, Any] = {}
    if overrides.get("type") is not None:
        changes["tx_type"] = TxType(overrides["type"])
    if overrides.get("income_class") is not None:
        value = overrides["income_class"]
        changes["income_class"] = IncomeClass(value) if value else None
    if overrides.get("payee") is not None:
        changes["payee"] = overrides["payee"] or None
    if overrides.get("purpose") is not None:
        changes["purpose"] = overrides["purpose"] or None
    if overrides.get("transfer_expense") is not None:
        changes["transfer_expense"] = bool(overrides["transfer_expense"])
    if not changes:
        return cat
    return replace(cat, provenance=Provenance.HUMAN, **changes)


class CategorizationService:
    def __init__(
        self,
        provider: Any,
        providers: Sequence[CategorizationProvider],
        *,
        escalate_below: float = DEFAULT_ESCALATE_BELOW,
    ) -> None:
        if not providers:
            raise ValueError("at least one categorization provider is required")
        self._backend = provider
        self._providers = list(providers)
        self._escalate_below = escalate_below

    # -- scan ---------------------------------------------------------------
    def categorize(
        self,
        period_id: str,
        start: date | None = None,
        end: date | None = None,
        *,
        actor: str = "auto",
        now: datetime | None = None,
    ) -> RunSummary:
        """Label every unlabeled transaction shape **of a case**.

        Only the case's own accounts and rows are touched, and the roster shown to
        the providers is the case's (D30) — so a transfer to an account registered in
        another case reads as money leaving *this* one. Existing labels are kept.
        """
        summary = RunSummary()
        moment = now or datetime.now(timezone.utc)
        with self._backend.unit_of_work() as uow:
            period = uow.periods.get(period_id)
            if period is None:
                raise KeyError(period_id)
            accounts = list(uow.accounts.list_by_period(period_id))
            by_id = {a.id: a for a in accounts}
            by_last4: dict[str, Account] = {}
            for account in accounts:
                # Only accounts whose last four are known can match a masked
                # account number in a description.
                if account.number_last4:
                    by_last4.setdefault(account.number_last4, account)

            transactions = list(uow.transactions.list_by_period(
                start or period.start_date, end or period.end_date))

            for provider in self._providers:
                if hasattr(provider, "set_accounts"):
                    provider.set_accounts(accounts)

            misses: list[tuple[str, TxContext]] = []
            for tx in transactions:
                account = by_id.get(tx.account_id)
                if account is None:
                    continue                        # another case's account
                summary.scanned += 1
                fingerprint = fingerprint_for(account, tx)
                if uow.decisions.exists(period_id, fingerprint):
                    summary.known += 1
                    continue
                misses.append((fingerprint, self._context(tx, account, by_last4)))

            labels = self._label([ctx for _fp, ctx in misses])
            for (fingerprint, _ctx), categorization in zip(misses, labels):
                uow.decisions.upsert(Decision(
                    fingerprint=fingerprint, categorization=categorization,
                    period_id=period_id))
                summary.labeled += 1
                if (categorization.confidence is None
                        or categorization.confidence < LOW_CONFIDENCE):
                    summary.low_confidence += 1

            uow.audit.append(AuditEntry(
                at=moment, actor=actor, action="categorize", entity="run",
                detail={
                    "period": period_id,
                    "scanned": summary.scanned,
                    "known": summary.known,
                    "labeled": summary.labeled,
                    "low_confidence": summary.low_confidence,
                    "providers": [p.name for p in self._providers],
                }))
            uow.commit()
        return summary

    # -- labels -------------------------------------------------------------
    def list_labels(
        self,
        period_id: str,
        *,
        tx_type: str | None = None,
        income_class: str | None = None,
        max_confidence: float | None = None,
        search: str | None = None,
        edited: bool | None = None,
        account_kind: str | None = None,
        min_rows: int | None = None,
        sort: str | None = None,
    ) -> list[LabelItem]:
        """The **case's** labels, filtered and ordered — one item per **shape**.

        ``min_rows`` keeps shapes covering at least that many rows, which is the
        filter that pairs with ``SORT_MOST_ROWS``: "show me what one edit moves".
        ``sort`` is one of :data:`SORTS`; ``None`` means the default, shakiest first.
        """
        with self._backend.unit_of_work() as uow:
            items = self._labels(uow, period_id)
        kept = [item for item in items
                if self._matches(item, tx_type, income_class, max_confidence,
                                 search, edited, account_kind, min_rows)]
        return self._ordered(kept, sort or SORT_SHAKIEST)

    @staticmethod
    def _ordered(items: Sequence[LabelItem], sort: str) -> list[LabelItem]:
        """The items in one of the review orders :data:`SORTS` names.

        Both orders end on the fingerprint, so the list is fully determined by the
        data: nothing about how a review looked can depend on dictionary order.
        """
        if sort not in SORTS:
            raise ValueError("unknown order %r: expected one of %s"
                             % (sort, ", ".join(SORTS)))
        if sort == SORT_MOST_ROWS:
            return sorted(items, key=lambda i: (-i.occurrences,
                                                _confidence_of(i),
                                                i.fingerprint))
        return sorted(items, key=lambda i: (_confidence_of(i),
                                            -abs(i.total_amount),
                                            i.fingerprint))

    def get_decision(self, period_id: str, ref: str) -> Decision | None:
        with self._backend.unit_of_work() as uow:
            try:
                fingerprint = self._resolve(uow, period_id, ref)
            except KeyError:
                return None
            return uow.decisions.get(period_id, fingerprint)

    # -- edit ---------------------------------------------------------------
    def edit(
        self,
        period_id: str,
        ref: str,
        *,
        actor: str,
        overrides: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> Decision:
        """Change a label. Marks it edited and re-provenances it as human."""
        moment = now or datetime.now(timezone.utc)
        with self._backend.unit_of_work() as uow:
            fingerprint = self._resolve(uow, period_id, ref)
            existing = uow.decisions.get(period_id, fingerprint)
            if existing is None:
                raise KeyError(fingerprint)
            categorization = _apply_overrides(existing.categorization, overrides)
            updated = Decision(
                fingerprint=fingerprint,
                categorization=categorization,
                edited_by=actor,
                edited_at=moment,
                period_id=period_id,
            )
            uow.decisions.upsert(updated)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor, action="edit", entity="decision",
                entity_id=fingerprint,
                detail={"period": period_id, "type": categorization.tx_type.value,
                        "changed": categorization is not existing.categorization}))
            uow.commit()
            return updated

    # -- internals ----------------------------------------------------------
    def _labels(self, uow: Any, period_id: str) -> list[LabelItem]:
        """The case's labels: its decisions, over the rows of its own accounts."""
        accounts = {a.id: a for a in uow.accounts.list_by_period(period_id)}
        period = uow.periods.get(period_id)
        aggregate: dict[str, dict[str, Any]] = {}
        if period is not None:
            for tx in uow.transactions.list_by_period(period.start_date,
                                                      period.end_date):
                account = accounts.get(tx.account_id)
                if account is None:
                    continue
                fingerprint = fingerprint_for(account, tx)
                entry = aggregate.setdefault(
                    fingerprint, {"count": 0, "total": Decimal("0"),
                                  "sample": tx.description, "kind": account.kind})
                entry["count"] += 1
                entry["total"] += tx.amount

        items = []
        for decision in uow.decisions.list_by_period(period_id):
            entry = aggregate.get(decision.fingerprint)
            items.append(LabelItem(
                fingerprint=decision.fingerprint,
                categorization=decision.categorization,
                occurrences=entry["count"] if entry else 0,
                total_amount=entry["total"] if entry else Decimal("0"),
                sample_description=entry["sample"] if entry else "",
                edited_by=decision.edited_by,
                # Every row of a shape shares its kind — the kind is part of the key
                # — so one row's kind is the shape's.
                account_kind=entry["kind"] if entry else None,
            ))
        return items

    @staticmethod
    def _matches(item: LabelItem, tx_type: str | None, income_class: str | None,
                 max_confidence: float | None, search: str | None,
                 edited: bool | None, account_kind: str | None = None,
                 min_rows: int | None = None) -> bool:
        cat = item.categorization
        if tx_type is not None and cat.tx_type.value != tx_type:
            return False
        if income_class is not None and (
                cat.income_class is None or cat.income_class.value != income_class):
            return False
        if max_confidence is not None and (
                cat.confidence is None or cat.confidence > max_confidence):
            return False
        if search is not None and search.lower() not in item.sample_description.lower():
            return False
        if edited is True and not item.edited_by:
            return False
        if account_kind is not None and (
                item.account_kind is None or item.account_kind.value != account_kind):
            return False
        if min_rows is not None and item.occurrences < min_rows:
            return False
        return True

    @staticmethod
    def _resolve(uow: Any, period_id: str, ref: str) -> str:
        """Resolve a full fingerprint or an unambiguous prefix **within a case**."""
        ref = ref.strip()
        if uow.decisions.get(period_id, ref) is not None:
            return ref
        matches = [d.fingerprint for d in uow.decisions.list_by_period(period_id)
                   if d.fingerprint.startswith(ref)]
        if not matches:
            raise KeyError(ref)
        if len(matches) > 1:
            raise ValueError(
                "ambiguous fingerprint prefix %r matches %d labels"
                % (ref, len(matches)))
        return matches[0]

    def _context(self, tx: Transaction, account: Account,
                 by_last4: dict[str, Account]) -> TxContext:
        """The context for one row, including whether its counterparty is ours.

        A destination we can name *and* find in the registry is internal; anything
        else — a name we cannot find, or no account number at all — is money
        leaving the estate. That is the whole rule, and the registry is the only
        thing that decides it.
        """
        ctx = TxContext.from_transaction(tx, account)
        last4 = extract_last4(tx.description)
        return replace(ctx, counterparty_registered=bool(last4 and last4 in by_last4))

    def _label(self, contexts: Sequence[TxContext]) -> list[Categorization]:
        """Run the provider chain over ``contexts``, escalating the uncertain."""
        results: list[Categorization | None] = [None] * len(contexts)
        pending = list(range(len(contexts)))
        for position, provider in enumerate(self._providers):
            if not pending:
                break
            is_last = position == len(self._providers) - 1
            batch = [contexts[i] for i in pending]
            produced = self._invoke(provider, batch)
            remaining = []
            for index, categorization in zip(pending, produced):
                if categorization is None:
                    remaining.append(index)
                elif is_last or (
                        categorization.confidence is not None
                        and categorization.confidence >= self._escalate_below):
                    results[index] = categorization
                else:
                    remaining.append(index)
            pending = remaining

        for index in pending:
            results[index] = Categorization(
                tx_type=TxType.NONE, provenance=Provenance.RULE, confidence=0.0,
                rationale="no provider produced a confident label")
        return [cat for cat in results if cat is not None]

    @staticmethod
    def _invoke(provider: CategorizationProvider,
                batch: Sequence[TxContext]) -> Sequence[Categorization]:
        if hasattr(provider, "propose_many"):
            return list(provider.propose_many(batch))
        return [provider.propose(ctx) for ctx in batch]
