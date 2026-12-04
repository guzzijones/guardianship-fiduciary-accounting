"""Tests for importing a statement through the application layer (D20).

The extractor's own tests check the reading; these check what the *application*
does with a reading — that a good one reaches the ledger with the engine's own
amounts, that a bad one reaches it not at all, and that a statement's contents
cannot leave the machine without someone saying so.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.domain import AccountKind
from guardianship_fiduciary_accounting.ingest.extract import (ExtractionRefused,
                                                              RemoteEndpointRefused)
from guardianship_fiduciary_accounting.workflow import State
from model_stub import StubModel

# A two-row table, and the mapping a model would answer with for it.
STATEMENT = ("Date,Amount,Description\n"
             "2026-01-02,10.00,Interest\n"
             "2026-01-03,-5.00,Coffee\n")
MAPPING = {"header_line": 1, "date_column": 0, "amount_column": 1,
           "description_columns": [2], "first_data_line": 2, "last_data_line": 3,
           "date_format": "YYYY-MM-DD"}


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the user's real configuration out of these tests."""
    monkeypatch.setenv("GFA_CONFIG_DIR", str(tmp_path / "config"))


def mapping(**overrides) -> dict:
    return dict(MAPPING, **overrides)


def write(tmp_path: Path, content: str, name: str = "s.csv") -> str:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return str(path)


def registered(app: App):
    """A period and one account, ready to import against."""
    period = app.add_period(case_number="C-1", court="Example County",
                            subject_name="Jordan", filer_name="Alex",
                            start_date=date(2025, 9, 16),
                            end_date=date(2026, 9, 16))
    account = app.add_account(period.id, "Ally Savings",
                              kind=AccountKind.SAVINGS, number_last4="0202")
    return period, account


def test_a_clean_read_reaches_the_ledger(any_store, tmp_path: Path) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period, held = registered(app)
        outcome = app.import_statement(
            write(tmp_path, STATEMENT), account="Ally Savings",
            period_id=period.id, client=StubModel(mapping()))

        assert outcome.rows == 2 and outcome.added == 2 and outcome.skipped == 0
        with provider.unit_of_work() as uow:
            loaded = list(uow.transactions.list_by_account(held.id))
        assert [tx.amount for tx in loaded] == [Decimal("10.00"), Decimal("-5.00")]
        assert loaded[0].date == date(2026, 1, 2)
        assert loaded[0].description == "Interest"
        # the line the row came from is kept, so a reviewer can go and look
        assert loaded[0].raw["line"] == 2


def test_the_engine_parses_the_amounts_not_the_model(any_store, tmp_path: Path) -> None:
    provider, settings = any_store
    # The statement prints money with a currency sign and thousands separators;
    # the engine's parse is what lands in the ledger. (Quoted, because the comma
    # inside the number would otherwise be a column break.)
    statement = ("Date,Amount,Description\n"
                 '2026-01-02,"$1,234.50",Interest\n')
    with App(settings) as app:
        period, held = registered(app)
        app.import_statement(write(tmp_path, statement), account="Ally Savings",
                             period_id=period.id,
                             client=StubModel(mapping(last_data_line=2)))
        with provider.unit_of_work() as uow:
            loaded = list(uow.transactions.list_by_account(held.id))
    assert loaded[0].amount == Decimal("1234.50")


def test_a_stated_balance_becomes_the_accounts_part_i_value(
        any_store, tmp_path: Path) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period, held = registered(app)
        outcome = app.import_statement(
            write(tmp_path, STATEMENT), account="Ally Savings",
            period_id=period.id,
            client=StubModel(mapping(closing_balance="1234.56")))

        assert outcome.balance == Decimal("1234.56")
        values = app.list_asset_values(period.id)
        assert len(values) == 1
        assert values[0].ending == Decimal("1234.56")
        # linked to the account, so the checklist can tell which assets are valued
        assert values[0].account_id == held.id

        steps = {step.key: step for step in app.workflow(period.id)}
        assert steps["statements"].state is State.DONE
        assert steps["assets"].state is State.DONE


def test_a_statement_without_a_balance_adds_no_value(any_store, tmp_path: Path) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period, _held = registered(app)
        outcome = app.import_statement(write(tmp_path, STATEMENT),
                                       account="Ally Savings", period_id=period.id,
                                       client=StubModel(mapping()))
        assert outcome.balance is None
        assert app.list_asset_values(period.id) == []


def test_reading_the_same_statement_twice_adds_nothing(any_store,
                                                      tmp_path: Path) -> None:
    _provider, settings = any_store
    path = write(tmp_path, STATEMENT)
    with App(settings) as app:
        period, _held = registered(app)
        app.import_statement(path, account="Ally Savings", period_id=period.id,
                             client=StubModel(mapping()))
        again = app.import_statement(path, account="Ally Savings",
                                     period_id=period.id,
                                     client=StubModel(mapping()))
    assert again.added == 0 and again.skipped == 2


def test_a_read_that_fails_the_gate_writes_nothing(any_store, tmp_path: Path) -> None:
    provider, settings = any_store
    # Column 1 holds the amount, not column 2 (the description), so no line reads.
    wrong = mapping(amount_column=2)
    with App(settings) as app:
        period, held = registered(app)
        with pytest.raises(ExtractionRefused):
            app.import_statement(write(tmp_path, STATEMENT), account="Ally Savings",
                                 period_id=period.id,
                                 client=StubModel(wrong, wrong, wrong))
        with provider.unit_of_work() as uow:
            assert list(uow.transactions.list_by_account(held.id)) == []


def test_an_unregistered_account_is_refused(any_store, tmp_path: Path) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period = app.add_period(case_number="C-1", court="Example County",
                                subject_name="Jordan", filer_name="Alex",
                                start_date=date(2025, 9, 16),
                                end_date=date(2026, 9, 16))
        app.add_account(period.id, "Ally Savings", kind=AccountKind.SAVINGS)
        with pytest.raises(ValueError) as exc:
            app.import_statement(write(tmp_path, STATEMENT), account="Vanguard",
                                 period_id=period.id,
                                 client=StubModel(mapping()))
    assert "Vanguard" in str(exc.value)


def test_a_remote_model_needs_consent(any_store, tmp_path: Path) -> None:
    # The statement's contents would leave the machine, so silence is a refusal.
    _provider, settings = any_store
    with App(settings) as app:
        period, _held = registered(app)
        with pytest.raises(RemoteEndpointRefused):
            app.import_statement(write(tmp_path, STATEMENT), account="Ally Savings",
                                 period_id=period.id,
                                 client=StubModel(mapping(), local=False))


def test_a_remote_model_is_allowed_when_the_user_says_so(any_store,
                                                        tmp_path: Path) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period, _held = registered(app)
        outcome = app.import_statement(
            write(tmp_path, STATEMENT), account="Ally Savings",
            period_id=period.id,
            client=StubModel(mapping(), local=False), allow_remote=True)
    assert outcome.added == 2


def test_the_import_is_recorded_in_the_audit_log(any_store, tmp_path: Path) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period, _held = registered(app)
        app.import_statement(write(tmp_path, STATEMENT), account="Ally Savings",
                             period_id=period.id, client=StubModel(mapping()))
        with provider.unit_of_work() as uow:
            entries = [entry for entry in uow.audit.list()
                       if entry.action == "import"]
    assert len(entries) == 1
    assert entries[0].detail["file"] == "s.csv"
    assert entries[0].detail["read"] == 2 and entries[0].detail["added"] == 2
    assert entries[0].detail["failed"] == []


# --------------------------------------------------------------------------- #
# undoing a read — the way back from a wrong account
# --------------------------------------------------------------------------- #
def test_the_undo_removes_exactly_that_import(any_store, tmp_path: Path) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period, held = registered(app)
        app.add_account(period.id, "Ally Checking", kind=AccountKind.CHECKING,
                        number_last4="0101")
        mine = write(tmp_path, STATEMENT, "checking.csv")
        yours = write(tmp_path, STATEMENT, "savings.csv")
        app.import_statement(mine, account="Ally Checking", period_id=period.id,
                             client=StubModel(mapping()))
        app.import_statement(yours, account="Ally Savings", period_id=period.id,
                             client=StubModel(mapping()))

        record = app.last_import()
        assert record is not None
        assert record.account_label == "Ally Savings" and record.added == 2

        removed = app.undo_import(record.import_id, actor="tester")

        assert removed == 2
        assert app.transaction_counts(period.id) == {"Ally Checking": 2,
                                                     "Ally Savings": 0}


def test_an_undo_is_recorded_and_cannot_happen_twice(any_store,
                                                     tmp_path: Path) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period, _held = registered(app)
        app.import_statement(write(tmp_path, STATEMENT), account="Ally Savings",
                             period_id=period.id, client=StubModel(mapping()))
        record = app.last_import()
        assert record is not None
        assert app.undo_import(record.import_id, actor="tester") == 2

        # once is once: the rows are gone, and the reversal is on the record
        assert app.undo_import(record.import_id, actor="tester") == 0
        with provider.unit_of_work() as uow:
            undos = [entry for entry in uow.audit.list()
                     if entry.action == "import.undo"]
        assert [entry.detail["removed"] for entry in undos] == [2, 0]


def test_there_is_nothing_to_undo_before_a_statement_is_read(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        registered(app)
        assert app.last_import() is None


def test_re_reading_after_an_undo_lands_on_the_labels_you_reviewed(
        any_store, tmp_path: Path) -> None:
    # Labels are keyed to a row's shape, not to the row, so undoing a mis-aimed read
    # and reading it again does not throw away a review.
    provider, settings = any_store
    with App(settings) as app:
        period, _held = registered(app)
        path = write(tmp_path, STATEMENT)
        app.import_statement(path, account="Ally Savings", period_id=period.id,
                             client=StubModel(mapping()))
        app.categorize(period.id, actor="tester")
        before = {(i.fingerprint, i.categorization.tx_type)
                  for i in app.list_labels(period.id)}

        record = app.last_import()
        assert record is not None
        app.undo_import(record.import_id, actor="tester")
        again = app.import_statement(path, account="Ally Savings",
                                     period_id=period.id,
                                     client=StubModel(mapping()))

        assert again.added == 2
        assert {(i.fingerprint, i.categorization.tx_type)
                for i in app.list_labels(period.id)} == before
