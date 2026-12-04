"""Tests for the categorization service (needs a live database).

The service is per case (D30): the roster, the rows and the labels are the case's,
so every test opens a period and threads its id through.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.categorize import (SORT_MOST_ROWS,
                                                          SORT_SHAKIEST,
                                                          CategorizationService,
                                                          RulesProvider,
                                                          fingerprint_for)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Categorization, Period,
                                                      Provenance, Transaction,
                                                      TxType)


def _period() -> Period:
    return Period(id=str(uuid.uuid4()), case_number="C-1",
                  court="Example County", subject_name="Jordan",
                  filer_name="Alex", start_date=date(2025, 9, 16),
                  end_date=date(2026, 9, 16))


def _account(period_id: str, last4: str, kind: AccountKind) -> Account:
    return Account(id=str(uuid.uuid4()), label="Ally x%s" % last4,
                   institution="Ally Bank", number_last4=last4, kind=kind,
                   name="Example", period_id=period_id)


def _tx(account_id: str, desc: str, amount: str, day: int = 1) -> Transaction:
    return Transaction(id=str(uuid.uuid4()), account_id=account_id,
                       date=date(2026, 1, day), amount=Decimal(amount),
                       description=desc, source="statement")


def _seed(provider):
    """The case's own accounts, and rows that mention one that is not.

    0505 is deliberately **not** registered: it is somebody else's account, and
    that is exactly what makes a transfer to it money leaving the case.
    """
    period = _period()
    checking = _account(period.id, "0101", AccountKind.CHECKING)
    brokerage = _account(period.id, "0404", AccountKind.BROKERAGE)
    transactions = [
        _tx(checking.id, "Interest Paid", "0.29"),
        _tx(checking.id, "SSA  TREAS 310 XXSOC SEC", "2892.50", 4),
        _tx(checking.id, "Internet transfer to Savings account XXXXXX0505", "-3500.00", 4),
        _tx(checking.id, "BlackBear Sports TV 10755 SAN DIEGO, CA", "-26.99", 6),
        _tx(brokerage.id, "Dividend", "258.50", 30),
    ]
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.accounts.add(checking)
        uow.accounts.add(brokerage)
        uow.transactions.add_many(transactions)
        uow.commit()
    return period.id, checking, brokerage, transactions


def _service(provider) -> CategorizationService:
    return CategorizationService(provider, [RulesProvider()])


def test_scan_labels_everything(provider) -> None:
    pid, checking, _brokerage, transactions = _seed(provider)
    service = _service(provider)

    summary = service.categorize(pid)
    assert (summary.scanned, summary.known, summary.labeled) == (5, 0, 5)
    assert summary.low_confidence == 1          # only the unknown merchant

    # a transfer to an account the case does not hold is an expense
    transfer = service.get_decision(pid, fingerprint_for(checking, transactions[2]))
    assert transfer is not None
    assert transfer.categorization.tx_type is TxType.EXPENSE
    assert transfer.categorization.transfer_expense is True
    assert not transfer.edited

    # every shape is listed, lowest confidence first
    labels = service.list_labels(pid)
    assert len(labels) == 5
    assert labels[0].sample_description.startswith("BlackBear")

    # replay does not relabel
    again = service.categorize(pid)
    assert (again.scanned, again.known, again.labeled) == (5, 5, 0)


def test_labels_filtering(provider) -> None:
    pid, _c, _b, _t = _seed(provider)
    service = _service(provider)
    service.categorize(pid)
    assert len(service.list_labels(pid, tx_type="income")) == 3   # interest, SS, dividend
    assert len(service.list_labels(pid, max_confidence=0.6)) == 1
    assert len(service.list_labels(pid, search="interest")) == 1


def test_the_list_is_one_row_per_shape_and_says_how_many_rows_it_covers(provider) -> None:
    """A label is keyed to a shape, so three identical rows are *one* thing to review.

    This is what makes reviewing by label cheaper than reviewing by row: the same
    decision covers all of them, and ``occurrences`` says how many that is.
    """
    pid, checking, _brokerage, _transactions = _seed(provider)
    merchant = "BlackBear Sports TV 10755 SAN DIEGO, CA"
    with provider.unit_of_work() as uow:
        uow.transactions.add_many([_tx(checking.id, merchant, "-26.99", 7),
                                   _tx(checking.id, merchant, "-26.99", 8)])
        uow.commit()

    service = _service(provider)
    service.categorize(pid)

    labels = service.list_labels(pid)
    assert len(labels) == 5                      # five *shapes*, not seven rows
    biggest = next(i for i in labels if i.sample_description.startswith("BlackBear"))
    assert biggest.occurrences == 3
    assert biggest.total_amount == Decimal("-80.97")
    # the kind, not the account: the shape's first field, and what a filter uses
    assert biggest.account_kind is AccountKind.CHECKING


def test_shapes_can_be_filtered_by_kind_and_by_how_many_rows_they_cover(provider) -> None:
    pid, checking, _brokerage, _transactions = _seed(provider)
    merchant = "BlackBear Sports TV 10755 SAN DIEGO, CA"
    with provider.unit_of_work() as uow:
        uow.transactions.add_many([_tx(checking.id, merchant, "-26.99", 7),
                                   _tx(checking.id, merchant, "-26.99", 8)])
        uow.commit()
    service = _service(provider)
    service.categorize(pid)

    kinds = service.list_labels(pid, account_kind="brokerage")
    assert [i.account_kind for i in kinds] == [AccountKind.BROKERAGE]

    # "show me only what one edit would move"
    covering = service.list_labels(pid, min_rows=3)
    assert [i.occurrences for i in covering] == [3]
    assert covering[0].sample_description.startswith("BlackBear")


def test_the_working_order_puts_the_shapes_covering_the_most_rows_first(provider) -> None:
    pid, checking, _brokerage, _transactions = _seed(provider)
    merchant = "BlackBear Sports TV 10755 SAN DIEGO, CA"
    with provider.unit_of_work() as uow:
        uow.transactions.add_many([_tx(checking.id, merchant, "-26.99", 7),
                                   _tx(checking.id, merchant, "-26.99", 8)])
        uow.commit()
    service = _service(provider)
    service.categorize(pid)

    # the default is the reviewing order: the least confident label first
    assert service.list_labels(pid, sort=SORT_SHAKIEST)[0].occurrences == 3
    # the working order is by impact: the shape covering the most rows first
    by_impact = service.list_labels(pid, sort=SORT_MOST_ROWS)
    assert by_impact[0].occurrences == 3
    assert [i.occurrences for i in by_impact] == [3, 1, 1, 1, 1]
    # and both are deterministic: the same list, twice
    assert [i.fingerprint for i in by_impact] == [
        i.fingerprint for i in service.list_labels(pid, sort=SORT_MOST_ROWS)]


def test_an_order_the_service_does_not_know_is_refused_by_name(provider) -> None:
    pid, _c, _b, _t = _seed(provider)
    with pytest.raises(ValueError) as exc:
        _service(provider).list_labels(pid, sort="by-vibes")
    assert "by-vibes" in str(exc.value)
    assert SORT_SHAKIEST in str(exc.value)       # the message says what is valid


def test_edit_marks_human(provider) -> None:
    pid, _c, _b, _t = _seed(provider)
    service = _service(provider)
    service.categorize(pid)

    reference = service.list_labels(pid)[0].fingerprint    # the low-confidence one
    decision = service.edit(pid, reference, actor="aaron", overrides={
        "type": "expense", "payee": "BlackBear Sports", "income_class": ""})
    assert decision.edited_by == "aaron" and decision.edited
    assert decision.categorization.provenance is Provenance.HUMAN
    assert decision.categorization.tx_type is TxType.EXPENSE
    assert decision.categorization.income_class is None
    assert decision.categorization.payee == "BlackBear Sports"
    assert [i.fingerprint for i in service.list_labels(pid, edited=True)] == [reference]


def test_edit_survives_replay(provider) -> None:
    pid, _c, _b, _t = _seed(provider)
    service = _service(provider)
    service.categorize(pid)
    reference = service.list_labels(pid)[0].fingerprint
    service.edit(pid, reference, actor="aaron", overrides={"type": "transfer"})

    service.categorize(pid)                                # re-run must not clobber

    decision = service.get_decision(pid, reference)
    assert decision.categorization.tx_type is TxType.TRANSFER
    assert decision.edited_by == "aaron"


def test_edit_by_prefix(provider) -> None:
    pid, _c, _b, _t = _seed(provider)
    service = _service(provider)
    service.categorize(pid)
    fingerprint = service.list_labels(pid)[0].fingerprint

    decision = service.edit(pid, fingerprint[:8], actor="aaron",
                            overrides={"payee": "X"})
    assert decision.fingerprint == fingerprint
    assert service.get_decision(pid, fingerprint[:8]).fingerprint == fingerprint


def test_edit_missing_raises(provider) -> None:
    with provider.unit_of_work() as uow:
        period = _period()
        uow.periods.add(period)
        uow.commit()
    service = _service(provider)
    try:
        service.edit(period.id, "missing", actor="aaron",
                     overrides={"type": "expense"})
    except KeyError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected KeyError")


def test_the_scan_respects_the_window(provider) -> None:
    pid, _c, _b, _t = _seed(provider)
    service = _service(provider)
    summary = service.categorize(pid, date(2026, 1, 1), date(2026, 1, 1))
    assert summary.scanned == 1


def test_two_cases_do_not_share_labels(provider) -> None:
    """Two cases share nothing (D30): the same shape is labeled per case."""
    first, checking, _b, _t = _seed(provider)
    second = _period()
    other = _account(second.id, "0101", AccountKind.CHECKING)
    with provider.unit_of_work() as uow:
        uow.periods.add(second)
        uow.accounts.add(other)
        uow.transactions.add_many([_tx(other.id, "Interest Paid", "0.29")])
        uow.commit()
    service = _service(provider)

    service.categorize(first)
    assert service.list_labels(second.id) == []       # the other case has no labels
    service.categorize(second.id)
    assert len(service.list_labels(first)) == 5
    assert len(service.list_labels(second.id)) == 1


# --------------------------------------------------------------------------- #
# rules -> model escalation
# --------------------------------------------------------------------------- #
class StubLlm:
    """A stand-in batch provider: labels by substring, records what it saw."""

    name = "llm"

    def __init__(self, mapping):
        self.mapping = mapping
        self.roster = None
        self.batches: list = []

    def set_accounts(self, accounts) -> None:
        self.roster = list(accounts)

    def propose_many(self, contexts):
        self.batches.append(list(contexts))
        out = []
        for ctx in contexts:
            for needle, categorization in self.mapping.items():
                if needle in ctx.description:
                    out.append(categorization)
                    break
            else:
                out.append(Categorization(tx_type=TxType.NONE,
                                          provenance=Provenance.PROVIDER,
                                          confidence=0.0, rationale="stub: unknown"))
        return out


def _labels():
    return {
        "BLACKBEAR": Categorization(tx_type=TxType.EXPENSE,
                                    provenance=Provenance.PROVIDER, confidence=0.95,
                                    payee="BlackBear Sports"),
        "ZELLE": Categorization(tx_type=TxType.TRANSFER,
                                provenance=Provenance.PROVIDER, confidence=0.6,
                                payee="Jane Doe",
                                rationale="person-to-person transfer"),
    }


def test_chain_escalates_only_the_tail(provider) -> None:
    pid, checking, _brokerage, _txs = _seed(provider)
    with provider.unit_of_work() as uow:
        uow.transactions.add_many([_tx(checking.id, "ZELLE TO JANE DOE", "-500.00", 7)])
        uow.commit()

    stub = StubLlm(_labels())
    service = CategorizationService(provider, [RulesProvider(), stub])
    summary = service.categorize(pid)

    assert (summary.scanned, summary.labeled) == (6, 6)
    assert summary.low_confidence == 1          # ZELLE at 0.6

    seen = [ctx.description for batch in stub.batches for ctx in batch]
    assert any("BLACKBEAR" in d for d in seen)
    assert any("ZELLE" in d for d in seen)
    assert not any("INTEREST" in d for d in seen)    # confident rules not escalated
    assert stub.roster is not None and len(stub.roster) == 2

    zelle = next(i for i in service.list_labels(pid)
                 if i.sample_description.startswith("ZELLE"))
    assert zelle.categorization.tx_type is TxType.TRANSFER
