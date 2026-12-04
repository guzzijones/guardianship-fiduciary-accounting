"""The repository conformance suite: the contract a store must satisfy.

Every storage provider must pass all of these. It runs against the one provider
there is — SQLite — and is kept as the *contract* rather than a test of SQLite, so
that a second store would be a package plus a fixture parameter rather than a
rewrite.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      AuditEntry,
                                                      Categorization, Change,
                                                      Decision, Liability,
                                                      LiabilityKind,
                                                      Period, Provenance,
                                                      ProviderRun,
                                                      ReportSnapshot,
                                                      Transaction, TxType,
                                                      Valuation)


def _period() -> Period:
    return Period(
        id=str(uuid.uuid4()),
        case_number="C-00-FM-00-000000",
        court="Example County, MD",
        subject_name="Jordan Example",
        filer_name="Alex Example",
        start_date=date(2025, 9, 16),
        end_date=date(2026, 9, 16))


def _account(period_id: str, last4: str = "0101") -> Account:
    return Account(
        id=str(uuid.uuid4()),
        label="Ally x%s" % last4,
        institution="Ally Bank",
        number_last4=last4,
        kind=AccountKind.CHECKING,
        name="Example",
        period_id=period_id)


def _tx(account_id: str, amount: str = "-26.99") -> Transaction:
    return Transaction(
        id=str(uuid.uuid4()),
        account_id=account_id,
        date=date(2026, 1, 1),
        amount=Decimal(amount),
        description="BLACKBEAR SPORTS TV",
        source="statement",
        raw={"Action": "Withdrawal"})


def _seed_period(provider) -> str:
    """A case to hang rows on — accounts and labels belong to one now (D30)."""
    period = _period()
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.commit()
    return period.id


def test_accounts_roundtrip(any_provider) -> None:
    pid = _seed_period(any_provider)
    a = _account(pid)
    with any_provider.unit_of_work() as uow:
        uow.accounts.add(a)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.accounts.get(a.id) == a
        assert uow.accounts.find_by_label(pid, "Ally x0101") == a
        assert uow.accounts.find_by_label(pid, "nope") is None
        assert [x.id for x in uow.accounts.find_by_last4(pid, "0101")] == [a.id]
        assert uow.accounts.find_by_last4(pid, "0000") == []
        assert [x.id for x in uow.accounts.list_by_period(pid)] == [a.id]


def test_account_update_and_delete(any_provider) -> None:
    """A rename is visible by the new label, and optional metadata may be null."""
    pid = _seed_period(any_provider)
    a = _account(pid)
    with any_provider.unit_of_work() as uow:
        uow.accounts.add(a)
        uow.commit()
    renamed = replace(a, label="Household Checking", number_last4=None,
                      name=None)
    with any_provider.unit_of_work() as uow:
        uow.accounts.update(renamed)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.accounts.find_by_label(pid, "Ally x0101") is None
        assert uow.accounts.find_by_label(pid, "Household Checking") == renamed
        uow.accounts.delete(a.id)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.accounts.list_by_period(pid) == []


def test_two_cases_may_share_an_account_label(any_provider) -> None:
    """The label is unique *within* a case, so 'Ally Checking' is reusable."""
    first = _seed_period(any_provider)
    second = _seed_period(any_provider)
    with any_provider.unit_of_work() as uow:
        uow.accounts.add(Account(id=str(uuid.uuid4()), label="Ally Checking",
                                 kind=AccountKind.CHECKING, period_id=first))
        uow.accounts.add(Account(id=str(uuid.uuid4()), label="Ally Checking",
                                 kind=AccountKind.CHECKING, period_id=second))
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert len(uow.accounts.list_by_period(first)) == 1
        assert len(uow.accounts.list_by_period(second)) == 1


def test_transactions_roundtrip_and_period_filter(any_provider) -> None:
    pid = _seed_period(any_provider)
    a = _account(pid)
    t = _tx(a.id)
    with any_provider.unit_of_work() as uow:
        uow.accounts.add(a)
        assert uow.transactions.add_many([t]) == 1
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.transactions.count() == 1
        got = uow.transactions.get(t.id)
        assert got is not None and got.amount == Decimal("-26.99")
        assert got.raw == {"Action": "Withdrawal"}
        assert [x.id for x in uow.transactions.list_by_account(a.id)] == [t.id]
        assert len(uow.transactions.list_by_period(date(2025, 9, 16), date(2026, 9, 16))) == 1
        assert uow.transactions.list_by_period(date(2024, 1, 1), date(2024, 12, 31)) == []
        assert [x.id for x in uow.transactions.list_all()] == [t.id]


def test_transactions_update_delete_and_find_by_import(any_provider) -> None:
    """The row operations an undo and the Records step are built on."""
    pid = _seed_period(any_provider)
    a = _account(pid)
    first = replace(_tx(a.id), import_id="run-1")
    second = replace(_tx(a.id), description="GIANT FOOD", import_id="run-2")
    with any_provider.unit_of_work() as uow:
        uow.accounts.add(a)
        uow.transactions.add_many([first, second])
        uow.commit()

    with any_provider.unit_of_work() as uow:
        assert [t.id for t in uow.transactions.list_by_import("run-1")] == [first.id]
        assert uow.transactions.list_by_import("nothing") == []
        # the import is carried through storage, not just held in memory
        assert uow.transactions.get(first.id).import_id == "run-1"

    # a correction, and the import it belongs to is unchanged
    edited = replace(first, description="MCDONALDS", amount=Decimal("-9.99"))
    with any_provider.unit_of_work() as uow:
        uow.transactions.update(edited)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        got = uow.transactions.get(first.id)
        assert got.description == "MCDONALDS" and got.amount == Decimal("-9.99")
        assert got.import_id == "run-1"

    with any_provider.unit_of_work() as uow:
        uow.transactions.delete(first.id)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.transactions.get(first.id) is None
        assert [t.id for t in uow.transactions.list_all()] == [second.id]

    with any_provider.unit_of_work() as uow:
        with pytest.raises(KeyError):
            uow.transactions.update(_tx(a.id))       # no such row


def test_decisions_upsert_and_edit_metadata(any_provider) -> None:
    pid = _seed_period(any_provider)
    cat = Categorization(tx_type=TxType.EXPENSE, provenance=Provenance.RULE)
    fp = "0" * 32
    with any_provider.unit_of_work() as uow:
        uow.decisions.upsert(Decision(fingerprint=fp, categorization=cat,
                                      period_id=pid))
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.decisions.exists(pid, fp)
        stored = uow.decisions.get(pid, fp)
        assert stored is not None and not stored.edited and stored.edited_by is None
        uow.decisions.upsert(Decision(
            fingerprint=fp,
            categorization=Categorization(tx_type=TxType.TRANSFER),
            edited_by="tester",
            edited_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            period_id=pid))
        uow.commit()
    with any_provider.unit_of_work() as uow:
        # upsert updates, it does not duplicate
        assert len(uow.decisions.list_by_period(pid)) == 1
        updated = uow.decisions.get(pid, fp)
        assert updated.categorization.tx_type is TxType.TRANSFER
        assert updated.edited and updated.edited_by == "tester"


def test_period_and_valuations(any_provider) -> None:
    period = Period(
        id=str(uuid.uuid4()),
        case_number="C-00-FM-00-000000",
        court="Example County, MD",
        subject_name="Jordan Example",
        filer_name="Alex Example",
        start_date=date(2025, 9, 16),
        end_date=date(2026, 9, 16))
    v = Valuation(
        id=str(uuid.uuid4()),
        period_id=period.id,
        category="B. Cash - Ally x0101",
        beginning=Decimal("14280.00"),
        ending=Decimal("2565.61"))
    with any_provider.unit_of_work() as uow:
        uow.periods.add(period)
        assert uow.valuations.add_many([v]) == 1
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.periods.get(period.id) == period
        assert [x.id for x in uow.valuations.list_by_period(period.id)] == [v.id]
        uow.valuations.delete(v.id)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert list(uow.valuations.list_by_period(period.id)) == []


def test_period_out_dir_round_trips(any_provider) -> None:
    """The one machine-local value in the store: where a case's artifacts go."""
    period = Period(
        id=str(uuid.uuid4()), case_number="X", court="Y", subject_name="S",
        filer_name="F", start_date=date(2025, 9, 16), end_date=date(2026, 9, 16),
        out_dir="/tmp/case")
    with any_provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.periods.get(period.id).out_dir == "/tmp/case"
        uow.periods.update(replace(period, out_dir="/elsewhere"))
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.periods.get(period.id).out_dir == "/elsewhere"


def test_changes_roundtrip(any_provider) -> None:
    """Part IV changes are rows (D29): per period, with their provenance kept."""
    period = Period(
        id=str(uuid.uuid4()), case_number="X", court="Y", subject_name="S",
        filer_name="F", start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    sold = Change(id=str(uuid.uuid4()), period_id=period.id, label="Real estate sold",
                  amount=Decimal("-15000"), provenance=Provenance.HUMAN, created_at=now)
    proposed = Change(id=str(uuid.uuid4()), period_id=period.id, label="Fees",
                      amount=Decimal("-10"), provenance=Provenance.PROVIDER,
                      source="stub@localhost", created_at=now)
    with any_provider.unit_of_work() as uow:
        uow.periods.add(period)
        assert uow.changes.add_many([sold, proposed]) == 2
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert [c.label for c in uow.changes.list_by_period(period.id)] == \
            ["Fees", "Real estate sold"]                       # ordered by label
        got = uow.changes.get(proposed.id)
        assert got.amount == Decimal("-10")
        assert got.provenance is Provenance.PROVIDER
        assert got.source == "stub@localhost"
        uow.changes.delete(sold.id)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert [c.id for c in uow.changes.list_by_period(period.id)] == [proposed.id]
        assert uow.changes.get(sold.id) is None


def test_liabilities_roundtrip(any_provider) -> None:
    """Part II rows are stated, per period, with their section and exact balance."""
    period = Period(
        id=str(uuid.uuid4()), case_number="X", court="Y", subject_name="S",
        filer_name="F", start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    auto = Liability(id=str(uuid.uuid4()), period_id=period.id,
                     kind=LiabilityKind.LOANS, description="Wells Fargo auto 1234",
                     balance=Decimal("4500.00"), source="statement")
    card = Liability(id=str(uuid.uuid4()), period_id=period.id,
                     kind=LiabilityKind.CREDIT_CARDS,
                     description="Chase Sapphire 4321", balance=Decimal("1200.10"))
    with any_provider.unit_of_work() as uow:
        uow.periods.add(period)
        assert uow.liabilities.add_many([auto, card]) == 2
        uow.commit()
    with any_provider.unit_of_work() as uow:
        stored = list(uow.liabilities.list_by_period(period.id))
        assert [item.description for item in stored] == \
            ["Chase Sapphire 4321", "Wells Fargo auto 1234"]      # ordered
        assert stored[1] == auto                                   # exact, with source
        assert stored[0].balance == Decimal("1200.10")
        uow.liabilities.delete(card.id)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert [item.id for item in uow.liabilities.list_by_period(period.id)] == \
            [auto.id]


def test_a_valuation_keeps_its_mortgage(any_provider) -> None:
    """Part I.A's mortgage columns round-trip — and stay absent when there is none."""
    pid = _seed_period(any_provider)
    house = Valuation(id=str(uuid.uuid4()), period_id=pid,
                      category="A. Real estate — 105 Sample St",
                      beginning=Decimal("15000"), ending=Decimal("15000"),
                      lender="Wells Fargo",
                      mortgage_beginning=Decimal("12000.00"),
                      mortgage_ending=Decimal("11400.00"))
    cash = Valuation(id=str(uuid.uuid4()), period_id=pid, category="B. Cash",
                     beginning=Decimal("100"), ending=Decimal("100"))
    with any_provider.unit_of_work() as uow:
        uow.valuations.add_many([house, cash])
        uow.commit()
    with any_provider.unit_of_work() as uow:
        stored = {v.category: v for v in uow.valuations.list_by_period(pid)}

    assert stored[house.category].lender == "Wells Fargo"
    assert stored[house.category].mortgage_beginning == Decimal("12000.00")
    assert stored[house.category].mortgage_ending == Decimal("11400.00")
    # a cash account has no mortgage at all — `None`, not zero
    assert stored["B. Cash"].lender is None
    assert stored["B. Cash"].mortgage_beginning is None
    assert stored["B. Cash"].mortgage_ending is None


def test_a_period_remembers_the_part_two_answer(any_provider) -> None:
    """The date a filer confirmed "none" is stored with the case, not recomputed."""
    stamped = datetime(2026, 10, 20, 12, 0)
    period = Period(
        id=str(uuid.uuid4()), case_number="X", court="Y", subject_name="S",
        filer_name="F", start_date=date(2025, 9, 16), end_date=date(2026, 9, 16),
        liabilities_reviewed_at=stamped)
    with any_provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.periods.get(period.id).liabilities_reviewed_at == stamped
        uow.periods.update(replace(period, liabilities_reviewed_at=None))
        uow.commit()
    with any_provider.unit_of_work() as uow:
        assert uow.periods.get(period.id).liabilities_reviewed_at is None


def test_provider_runs_and_snapshots_and_audit(any_provider) -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    period = Period(
        id=str(uuid.uuid4()), case_number="X", court="Y",
        subject_name="S", filer_name="F",
        start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    run = ProviderRun(id=str(uuid.uuid4()), provider="rules",
                      started_at=now, proposed=10, accepted=8)
    snap = ReportSnapshot(id=str(uuid.uuid4()), period_id=period.id,
                          created_at=now, payload={"income": "1.00"},
                          digest="deadbeef")
    with any_provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.provider_runs.add(run)
        uow.snapshots.add(snap)
        stored = uow.audit.append(AuditEntry(
            at=now, action="edit", entity="decision", entity_id="abc",
            actor="tester"))
        uow.commit()
    assert stored.id is not None
    with any_provider.unit_of_work() as uow:
        assert [r.id for r in uow.provider_runs.list()] == [run.id]
        assert [s.id for s in uow.snapshots.list_by_period(period.id)] == [snap.id]
        entries = list(uow.audit.list())
        assert entries and entries[0].action == "edit"
