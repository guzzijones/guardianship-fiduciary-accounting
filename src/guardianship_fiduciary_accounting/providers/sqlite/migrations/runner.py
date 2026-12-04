"""Running the SQLite store's migrations.

One place knows how to turn a URL — or a live engine — into an Alembic run, so
nothing else has to know how migrations are wired.

**Adopting a file that predates the history.** A database created before the
migrations existed already has the tables and no version stamp, and Alembic will not
guess one. :func:`adopt` recognises the shapes we have actually shipped and stamps
the file at the matching revision, so the revisions *after* that point run — which is
the whole reason the history exists. A file already at the current shape is stamped at
head and does nothing.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

HERE = Path(__file__).parent

# How to recognise a file written before the history. Each entry names a revision and
# a column: the column being **present** means the file was written at or before that
# point. A shape change that a file could have been written with adds a line here.
MARKERS: tuple[tuple[str, str, str], ...] = (
    ("0001_initial_schema", "accounts", "adapter"),
    ("0002_drop_account_adapter", "accounts", "owner"),
)
# The tables whose presence means "this file has been used", as opposed to a path
# nobody has opened yet.
_EVIDENCE = "accounts"


def config(url: str | None = None, *, connection: Any = None) -> Config:
    """An Alembic run for this store: a URL, or an engine the caller already has."""
    settings = Config(str(HERE / "alembic.ini"))
    settings.set_main_option("script_location", str(HERE))
    if url is not None:
        settings.set_main_option("sqlalchemy.url", url)
    if connection is not None:
        # Alembic's documented way of migrating an engine that is already open.
        settings.attributes["connection"] = connection
    return settings


def upgrade(url: str | None = None, *, connection: Any = None) -> None:
    """Bring the file up to date, adopting it first if it predates the history."""
    settings = config(url, connection=connection)
    adopt(settings)
    command.upgrade(settings, "head")


def downgrade(url: str | None = None, *, connection: Any = None,
              revision: str = "base") -> None:
    command.downgrade(config(url, connection=connection), revision)


def current(url: str | None = None, *, connection: Any = None) -> None:
    """Print the revision a file is at."""
    command.current(config(url, connection=connection))


def adopt(settings: Config) -> str | None:
    """Stamp a file that predates the history. Returns what it stamped, if anything."""
    held = settings.attributes.get("connection")
    engine = None
    connection = held
    if connection is None:
        engine = create_engine(settings.get_main_option("sqlalchemy.url"))
        connection = engine.connect()
    try:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        if "alembic_version" in tables or _EVIDENCE not in tables:
            return None                    # already managed, or nothing to adopt yet
        revision = _revision_for(inspector)
        command.stamp(settings, revision)
        return revision
    finally:
        if engine is not None:
            connection.close()
            engine.dispose()


def _revision_for(inspector: Any) -> str:
    for revision, table, column in MARKERS:
        names = {column_["name"] for column_ in inspector.get_columns(table)}
        if column in names:
            return revision
    return "head"


def revision(message: str, url: str | None = None, *, autogenerate: bool = False) -> None:
    """Write a new revision — a developer's convenience, not used at runtime."""
    command.revision(config(url), message=message, autogenerate=autogenerate)


__all__ = ["adopt", "config", "current", "downgrade", "revision", "upgrade"]
