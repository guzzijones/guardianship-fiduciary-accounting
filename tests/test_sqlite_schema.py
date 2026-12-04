"""Tests for the SQLite store's migrations, and for adopting a file without a version.

The store is a file the application opens, not a server somebody administers, so two
things need proving: a new file is created correctly, and a file written **before the
migrations existed** is recognised, stamped at the right revision and brought forward
— which is the whole reason the history exists.

``create_all`` alone could not do either. It creates a table that is missing and
silently ignores one that already exists, so a file kept that version's columns and the
next write failed on a constraint the code had stopped satisfying:

    sqlite3.IntegrityError: NOT NULL constraint failed: accounts.owner
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date

import pytest

from guardianship_fiduciary_accounting.domain import Account, AccountKind, Period
from sqlalchemy import create_engine

from guardianship_fiduciary_accounting.providers.sqlite import (SqliteProvider,
                                                              migrations, orm)

EXPECTED_TABLES = {
    "accounts", "transactions", "decisions", "provider_runs",
    "periods", "valuations", "liabilities", "changes", "report_snapshots",
    "audit_log",
}
HEAD = "0011_mortgage"

def _make_old_file(path, *, adapter: bool = False) -> None:
    """A file as an earlier version left it.

    Which is: today's tables — ``create_all`` always made all of them — **plus** the
    account columns a later revision removes, and no version stamp, because the
    migrations did not exist yet.
    """
    engine = create_engine("sqlite:///%s" % path)
    try:
        orm.Base.metadata.create_all(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE accounts ADD COLUMN owner VARCHAR(32) NOT NULL "
                "DEFAULT 'self'")
            if adapter:
                connection.exec_driver_sql(
                    "ALTER TABLE accounts ADD COLUMN adapter VARCHAR(64)")
            connection.exec_driver_sql(
                "INSERT INTO periods (id, case_number, court, subject_name, "
                "filer_name, start_date, end_date) "
                "VALUES ('p1', 'C-1', 'X', 'S', 'F', '2025-09-16', '2026-09-16')")
            connection.exec_driver_sql(
                "INSERT INTO accounts (id, period_id, label, owner, kind) "
                "VALUES ('a1', 'p1', 'Ally Checking', 'self', 'checking')")
    finally:
        engine.dispose()


def _columns(path, table: str = "accounts") -> list[str]:
    con = sqlite3.connect(path)
    try:
        return [row[1] for row in con.execute("PRAGMA table_info(%s)" % table)]
    finally:
        con.close()


def _version(path) -> str:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    finally:
        con.close()


# --------------------------------------------------------------------------- #
# a new file
# --------------------------------------------------------------------------- #
def test_a_fresh_file_is_created_at_head(tmp_path) -> None:
    path = tmp_path / "fresh.sqlite3"
    provider = SqliteProvider("sqlite:///%s" % path)
    try:
        assert set(_columns(path)) == {"id", "period_id", "label", "kind",
                                       "institution", "number_last4", "name"}
        # and the column a later revision adds is there too
        assert "import_id" in _columns(path, "transactions")
        # Part I.A's mortgage columns, and Part II's dated answer
        assert {"lender", "mortgage_beginning", "mortgage_ending"} <= \
            set(_columns(path, "valuations"))
        assert "liabilities_reviewed_at" in _columns(path, "periods")
    finally:
        provider.dispose()
    assert _version(path) == HEAD


def test_the_version_table_is_the_only_extra_thing(tmp_path) -> None:
    path = tmp_path / "fresh.sqlite3"
    con = sqlite3.connect(path)
    con.close()
    provider = SqliteProvider("sqlite:///%s" % path)
    provider.dispose()

    con = sqlite3.connect(path)
    tables = {row[0] for row in
              con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert tables == EXPECTED_TABLES | {"alembic_version"}


def test_opening_a_current_file_changes_nothing(tmp_path) -> None:
    path = tmp_path / "fresh.sqlite3"
    SqliteProvider("sqlite:///%s" % path).dispose()
    before = _columns(path)
    provider = SqliteProvider("sqlite:///%s" % path)
    try:
        with provider.unit_of_work() as uow:
            assert list(uow.accounts.list_by_period("none")) == []
    finally:
        provider.dispose()
    assert _columns(path) == before


# --------------------------------------------------------------------------- #
# a file written before the history existed
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("adapter", [False, True],
                         ids=["before 0003", "before 0002"])
def test_an_old_file_is_adopted_and_brought_forward(tmp_path, adapter) -> None:
    path = tmp_path / "old.sqlite3"
    _make_old_file(path, adapter=adapter)

    provider = SqliteProvider("sqlite:///%s" % path)
    try:
        with provider.unit_of_work() as uow:
            # 0006 empties the store to rebuild two of its tables (D30), so the old
            # account is gone — what this proves is that the file is brought forward
            # cleanly and the schema is the new one.
            assert uow.accounts.list_by_period("p1") == []
    finally:
        provider.dispose()

    assert _columns(path) == ["id", "period_id", "label", "kind", "institution",
                              "number_last4", "name"]
    assert "import_id" in _columns(path, "transactions")
    assert _version(path) == HEAD


def test_the_repaired_file_accepts_a_write(tmp_path) -> None:
    # the thing that failed for the user: adding an account with no `owner`
    path = tmp_path / "old.sqlite3"
    _make_old_file(path)
    provider = SqliteProvider("sqlite:///%s" % path)
    try:
        period = Period(id=str(uuid.uuid4()), case_number="C-1", court="X",
                        subject_name="S", filer_name="F",
                        start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
        with provider.unit_of_work() as uow:
            uow.periods.add(period)
            uow.accounts.add(Account(id=str(uuid.uuid4()), label="ally",
                                     kind=AccountKind.CHECKING, institution="ally",
                                     number_last4="0101", name="ally",
                                     period_id=period.id))
            uow.commit()
    finally:
        provider.dispose()


def test_adoption_stamps_the_revision_the_shape_matches(tmp_path) -> None:
    # The revision matters: stamping at head would look fine here and would mean the
    # revisions *after* the file's shape never ran.
    for adapter, expected in ((True, "0001_initial_schema"),
                              (False, "0002_drop_account_adapter")):
        path = tmp_path / ("old-%s.sqlite3" % adapter)
        _make_old_file(path, adapter=adapter)
        settings = migrations.config("sqlite:///%s" % path)
        assert migrations.adopt(settings) == expected
        assert migrations.adopt(settings) is None      # already stamped: once only


def test_a_file_already_at_head_is_stamped_at_head(tmp_path) -> None:
    path = tmp_path / "current.sqlite3"
    _make_old_file(path)
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE accounts DROP COLUMN owner")
    con.commit()
    con.close()

    settings = migrations.config("sqlite:///%s" % path)
    assert migrations.adopt(settings) == "head"


def test_a_file_nobody_has_opened_is_not_stamped(tmp_path) -> None:
    path = tmp_path / "empty.sqlite3"
    sqlite3.connect(path).close()
    settings = migrations.config("sqlite:///%s" % path)
    assert migrations.adopt(settings) is None          # nothing to adopt yet


def test_a_migrated_file_keeps_its_other_rows(tmp_path) -> None:
    path = tmp_path / "old.sqlite3"
    _make_old_file(path)

    provider = SqliteProvider("sqlite:///%s" % path)
    period = Period(id=str(uuid.uuid4()), case_number="C-1", court="X",
                    subject_name="S", filer_name="F",
                    start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.commit()
    provider.dispose()

    again = SqliteProvider("sqlite:///%s" % path)
    try:
        with again.unit_of_work() as uow:
            assert [p.case_number for p in uow.periods.list()] == ["C-1"]
    finally:
        again.dispose()


# --------------------------------------------------------------------------- #
# down and up again
# --------------------------------------------------------------------------- #
def test_downgrade_and_upgrade_round_trip(tmp_path) -> None:
    path = tmp_path / "fresh.sqlite3"
    url = "sqlite:///%s" % path
    SqliteProvider(url).dispose()

    migrations.downgrade(url)
    con = sqlite3.connect(path)
    tables = {row[0] for row in
              con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert tables == {"alembic_version"}          # every table gone

    migrations.upgrade(url)
    provider = SqliteProvider(url)                 # and back, ready to use
    try:
        with provider.unit_of_work() as uow:
            assert list(uow.accounts.list_by_period("none")) == []
    finally:
        provider.dispose()


# --------------------------------------------------------------------------- #
# the check that the migrations did what they said
# --------------------------------------------------------------------------- #
def test_a_missing_column_is_reported_by_name(tmp_path) -> None:
    path = tmp_path / "damaged.sqlite3"
    _make_old_file(path)
    con = sqlite3.connect(path)
    # a column this build writes and the file lacks: the migrations know nothing about
    # it, so the shape check has to be what catches it
    con.execute("ALTER TABLE transactions DROP COLUMN external_id")
    con.commit()
    con.close()

    with pytest.raises(RuntimeError) as exc:
        SqliteProvider("sqlite:///%s" % path)
    assert "transactions.external_id" in str(exc.value)
    assert "fresh database file" in str(exc.value)


def test_a_missing_table_is_reported_by_name(tmp_path) -> None:
    path = tmp_path / "damaged.sqlite3"
    _make_old_file(path)
    con = sqlite3.connect(path)
    con.execute("DROP TABLE valuations")
    con.commit()
    con.close()

    with pytest.raises(RuntimeError) as exc:
        SqliteProvider("sqlite:///%s" % path)
    assert "no valuations table" in str(exc.value)


def test_a_leftover_not_null_column_is_reported_by_name(tmp_path) -> None:
    path = tmp_path / "damaged.sqlite3"
    _make_old_file(path)
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE transactions ADD COLUMN oldflag VARCHAR(8) NOT NULL "
                "DEFAULT 'x'")
    con.commit()
    con.close()

    with pytest.raises(RuntimeError) as exc:
        SqliteProvider("sqlite:///%s" % path)
    assert "transactions.oldflag" in str(exc.value)
    assert "no longer fills it" in str(exc.value)


def test_a_leftover_nullable_column_is_left_alone(tmp_path) -> None:
    path = tmp_path / "legacy.sqlite3"
    _make_old_file(path)
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE accounts ADD COLUMN legacy VARCHAR(8)")
    con.commit()
    con.close()

    provider = SqliteProvider("sqlite:///%s" % path)     # does not raise
    provider.dispose()
