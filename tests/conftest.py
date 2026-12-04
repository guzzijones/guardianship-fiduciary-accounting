"""Fixtures for the suite.

There is **one** store: a SQLite file. The fixture names below — ``provider``,
``any_provider``, ``any_store``, ``database_url`` — are the ones the suite already
used when there were two, and they are kept deliberately: the conformance contract in
``test_repository_contract`` runs against them, so a second provider would be a
fixture parameter again and nothing else would have to change.

Every fixture hands a test a **fresh, empty** file, so tests cannot see each other's
rows and the order they run in does not matter.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def database_url(tmp_path) -> str:
    """A fresh, empty SQLite file for one test."""
    return "sqlite:///%s" % (tmp_path / "store.sqlite3")


@pytest.fixture
def provider(database_url):
    """A fresh, empty store."""
    from guardianship_fiduciary_accounting.providers.sqlite import SqliteProvider

    instance = SqliteProvider(database_url)
    try:
        yield instance
    finally:
        instance.dispose()


@pytest.fixture
def any_provider(provider):
    """The conformance suite's name for "a provider to test"."""
    return provider


@pytest.fixture
def any_store(database_url):
    """A store, and ``Settings`` pointing at the same file."""
    from guardianship_fiduciary_accounting.providers.sqlite import SqliteProvider
    from guardianship_fiduciary_accounting.settings import Settings

    instance = SqliteProvider(database_url)
    settings = Settings(database_url=database_url, providers=("rules",))
    try:
        yield instance, settings
    finally:
        instance.dispose()
