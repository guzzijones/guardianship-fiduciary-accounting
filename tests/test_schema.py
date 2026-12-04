"""The schema contract: a fresh store has exactly the tables the code expects.

There is one store, so this is the shape a SQLite file is created with — and the
shape :func:`~..providers.sqlite.schema.check_shape` refuses to run against if it
drifts. Catching a file up is tested in ``test_sqlite_schema``.
"""
from __future__ import annotations

from sqlalchemy import inspect

from guardianship_fiduciary_accounting.providers.sqlite import SqliteProvider, orm
from guardianship_fiduciary_accounting.providers.sqlite import schema

EXPECTED_TABLES = {
    "accounts", "transactions", "decisions", "provider_runs",
    "periods", "valuations", "liabilities", "changes", "report_snapshots",
    "audit_log",
}


def test_a_fresh_store_has_exactly_the_expected_tables(database_url: str) -> None:
    provider = SqliteProvider(database_url)
    try:
        # plus the one Alembic keeps its own version in
        assert set(inspect(provider.engine).get_table_names()) == (
            EXPECTED_TABLES | {"alembic_version"})
    finally:
        provider.dispose()


def test_the_orm_and_the_file_agree(database_url: str) -> None:
    # check_shape raises on any drift, so this passing *is* the assertion: the
    # columns the code writes are the columns the file has, and none that is
    # NOT NULL has been left behind.
    provider = SqliteProvider(database_url)
    try:
        schema.check_shape(provider.engine)
        assert set(orm.Base.metadata.tables) == EXPECTED_TABLES
    finally:
        provider.dispose()


def test_opening_the_same_file_twice_is_harmless(database_url: str) -> None:
    for _ in range(2):
        provider = SqliteProvider(database_url)
        try:
            with provider.unit_of_work() as uow:
                assert list(uow.accounts.list_by_period("none")) == []
        finally:
            provider.dispose()
