"""Tests for the application layer — the surface both adapters share."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App, LabelEdit, LabelFilter
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Provenance, Transaction)
from guardianship_fiduciary_accounting.settings import Settings


def test_app_requires_a_database_url() -> None:
    with pytest.raises(ValueError):
        App(Settings(database_url=None))


def test_a_url_that_is_not_sqlite_is_refused_by_name() -> None:
    # "I pointed it at Postgres and it quietly made a local file" is not a mistake
    # anyone should have to debug.
    with pytest.raises(ValueError) as exc:
        App(Settings(database_url="postgresql://x/y"))
    assert "only SQLite is supported" in str(exc.value)


def test_meta_exposes_the_vocabulary() -> None:
    # no connection is made until a query runs, so a dummy URL is fine here
    with App(Settings(database_url="sqlite://")) as app:
        meta = app.meta()
    assert {"types", "income_classes", "account_kinds",
            "provenances", "providers"} <= set(meta)
    assert "income" in meta["types"]
    assert "social security" in meta["income_classes"]
    assert "rules" in meta["providers"] and "ollama" in meta["providers"]


def test_label_edit_helpers() -> None:
    assert LabelEdit().is_empty
    assert not LabelEdit(payee="X").is_empty
    assert LabelEdit(type="expense", transfer_expense=True).overrides() == {
        "type": "expense", "income_class": None, "payee": None,
        "purpose": None, "transfer_expense": True}


def test_label_filter_defaults() -> None:
    empty = LabelFilter()
    assert empty.tx_type is None and empty.edited is None


def _case(app) -> str:
    period = app.add_period(case_number="C-1", court="Example County",
                            subject_name="Jordan", filer_name="Alex",
                            start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    return period.id


def test_app_use_cases_roundtrip(provider, database_url) -> None:
    with App(Settings(database_url=database_url, providers=("rules",))) as app:
        pid = _case(app)
        checking = Account(id=str(uuid.uuid4()), label="Ally Checking",
                           institution="Ally Bank", number_last4="0101",
                           kind=AccountKind.CHECKING, name="Example", period_id=pid)
        transaction = Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                                  date=date(2026, 1, 6), amount=Decimal("-88.10"),
                                  description="KOHLS #1043", source="statement")
        with provider.unit_of_work() as uow:
            uow.accounts.add(checking)
            uow.transactions.add_many([transaction])
            uow.commit()

        summary = app.categorize(pid, actor="tester")
        assert (summary.scanned, summary.labeled) == (1, 1)

        labels = app.list_labels(pid, LabelFilter())
        assert len(labels) == 1
        reference = labels[0].fingerprint
        assert len(app.list_labels(pid, LabelFilter(max_confidence=0.6))) == 1
        assert app.list_labels(pid, LabelFilter(search="nothing")) == []

        decision = app.edit_label(pid, reference, LabelEdit(payee="Kohl's"),
                                  actor="tester")
        assert decision.edited_by == "tester"
        assert decision.categorization.provenance is Provenance.HUMAN
        assert app.counts(pid)["edited"] == 1
        assert app.get_label(pid, reference[:8]).fingerprint == reference

        with pytest.raises(ValueError):
            app.edit_label(pid, reference, LabelEdit())


# --------------------------------------------------------------------------- #
# the Records step: the rows themselves
# --------------------------------------------------------------------------- #
def test_a_record_filter_constrains_one_column_at_a_time() -> None:
    from guardianship_fiduciary_accounting.app import RecordFilter

    from guardianship_fiduciary_accounting.domain import (Account, Categorization,
                                                          IncomeClass,
                                                          Provenance, TxType)
    from guardianship_fiduciary_accounting.app import RecordItem

    held = Account(id="a", label="Ally Checking", kind=AccountKind.CHECKING)
    item = RecordItem(
        transaction=Transaction(id="t", account_id="a", date=date(2026, 1, 6),
                                amount=Decimal("-88.10"), description="KOHLS #1043",
                                source="model"),
        account=held, fingerprint="fp",
        categorization=Categorization(tx_type=TxType.EXPENSE,
                                      income_class=IncomeClass.OTHER,
                                      payee="Kohl's", provenance=Provenance.RULE))

    assert RecordFilter().matches(item)                     # nothing constrained
    assert RecordFilter(account="Ally Checking").matches(item)
    assert not RecordFilter(account="Ally Savings").matches(item)
    assert RecordFilter(date_from=date(2026, 1, 1),
                        date_to=date(2026, 12, 31)).matches(item)
    assert not RecordFilter(date_from=date(2026, 2, 1)).matches(item)
    assert RecordFilter(amount_from=Decimal("-100"),
                        amount_to=Decimal("-1")).matches(item)
    assert not RecordFilter(amount_to=Decimal("-100")).matches(item)
    assert RecordFilter(description="kohls").matches(item)   # case-insensitive
    assert not RecordFilter(description="giant").matches(item)
    assert RecordFilter(tx_type="expense", income_class="other").matches(item)
    assert not RecordFilter(tx_type="income").matches(item)
    assert RecordFilter(payee="kohl").matches(item)
    assert RecordFilter(source="model").matches(item)
    assert not RecordFilter(source="manual").matches(item)
    # one shape, by the key the labels step shows
    assert RecordFilter(shape="fp").matches(item)
    assert RecordFilter(shape="f").matches(item)          # the shown prefix is enough
    assert not RecordFilter(shape="other").matches(item)


def test_a_row_with_no_label_matches_only_the_columns_it_has() -> None:
    from guardianship_fiduciary_accounting.app import RecordFilter, RecordItem

    from guardianship_fiduciary_accounting.domain import (Account, AccountKind)

    held = Account(id="a", label="Ally Checking", kind=AccountKind.CHECKING)
    unlabeled = RecordItem(
        transaction=Transaction(id="t", account_id="a", date=date(2026, 1, 6),
                                amount=Decimal("-88.10"), description="KOHLS",
                                source="model"),
        account=held, fingerprint="fp", categorization=None)
    # "nothing decided" is not "none": a type filter must not match an unlabeled row
    assert RecordFilter(description="kohls").matches(unlabeled)
    assert not RecordFilter(tx_type="expense").matches(unlabeled)
    assert not RecordFilter(payee="kohl").matches(unlabeled)


def test_records_can_be_listed_filtered_added_changed_and_removed(any_store) -> None:
    from guardianship_fiduciary_accounting.app import RecordEdit, RecordFilter

    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        checking = app.add_account(pid, "Ally Checking", kind=AccountKind.CHECKING)
        savings = app.add_account(pid, "Ally Savings", kind=AccountKind.SAVINGS)
        with provider.unit_of_work() as uow:
            uow.transactions.add_many([
                Transaction(id="t1", account_id=checking.id, date=date(2026, 1, 6),
                            amount=Decimal("-88.10"), description="KOHLS #1043",
                            source="model"),
                Transaction(id="t2", account_id=checking.id, date=date(2026, 1, 7),
                            amount=Decimal("-24.00"), description="GIANT FOOD",
                            source="model")])
            uow.commit()

        assert [r.transaction.id for r in app.list_records(period_id=pid)] == \
            ["t1", "t2"]
        narrowed = app.list_records(RecordFilter(description="giant"),
                                     period_id=pid)
        assert [r.transaction.id for r in narrowed] == ["t2"]
        assert app.list_records(RecordFilter(source="manual"), period_id=pid) == []

        # a row entered by hand is marked as such, and is not ours to forget
        added = app.add_record(period_id=pid, account="Ally Savings",
                               date=date(2026, 2, 1), amount=Decimal("-12.50"),
                               description="PARKING", actor="tester")
        assert added.transaction.source == "manual"
        assert [r.transaction.id for r in app.list_records(
            RecordFilter(source="manual"), period_id=pid)] == [added.transaction.id]

        # moving a row to another account — the wrong-account fix, one row at a time
        moved = app.edit_record("t1", RecordEdit(account="Ally Savings"),
                                period_id=pid, actor="tester")
        assert moved.account.label == "Ally Savings"
        assert {r.transaction.id for r in app.list_records(
            RecordFilter(account="Ally Savings"), period_id=pid)} == {
                "t1", added.transaction.id}

        # and a correction to what the row says
        app.edit_record("t2", RecordEdit(amount=Decimal("-25.00"),
                                         description="GIANT FOOD INC"),
                        period_id=pid, actor="tester")
        assert {r.transaction.id: r.transaction.amount
                for r in app.list_records(period_id=pid)}["t2"] == Decimal("-25.00")

        assert app.remove_record("t2", actor="tester") == "GIANT FOOD INC"
        assert {r.transaction.id for r in app.list_records(period_id=pid)} == {
            "t1", added.transaction.id}


def test_a_record_edit_that_changes_nothing_is_refused(any_store) -> None:
    from guardianship_fiduciary_accounting.app import RecordEdit

    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        held = app.add_account(pid, "Ally Checking", kind=AccountKind.CHECKING)
        with provider.unit_of_work() as uow:
            uow.transactions.add_many([Transaction(
                id="t1", account_id=held.id, date=date(2026, 1, 6),
                amount=Decimal("-88.10"), description="KOHLS", source="model")])
            uow.commit()
        with pytest.raises(ValueError):
            app.edit_record("t1", RecordEdit(), period_id=pid)
        with pytest.raises(ValueError):
            app.edit_record("nope", RecordEdit(amount=Decimal("-1")), period_id=pid)
        with pytest.raises(ValueError):
            app.remove_record("nope")


def test_every_record_change_is_on_the_record(any_store) -> None:
    from guardianship_fiduciary_accounting.app import RecordEdit

    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        held = app.add_account(pid, "Ally Checking", kind=AccountKind.CHECKING)
        app.add_record(period_id=pid, account="Ally Checking", date=date(2026, 1, 6),
                       amount=Decimal("-88.10"), description="KOHLS", actor="tester")
        record = app.list_records(period_id=pid)[0]
        app.edit_record(record.transaction.id, RecordEdit(description="KOHLS #1043"),
                        period_id=pid, actor="tester")
        app.remove_record(record.transaction.id, actor="tester")
        with provider.unit_of_work() as uow:
            entries = [e for e in uow.audit.list() if e.action == "record"]
    assert [e.detail["op"] for e in entries] == ["add", "edit", "remove"]
    assert entries[1].detail["changed"] == ["description"]
    assert all(e.actor == "tester" for e in entries)
