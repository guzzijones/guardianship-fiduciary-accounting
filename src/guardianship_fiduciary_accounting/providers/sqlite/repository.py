"""SQLite provider: the shared SQLAlchemy repositories over the SQLite ORM.

Embedded target — no database server. Foreign keys are enabled per connection
(SQLite defaults them off), and the schema is created on first use **and brought up
to date** (:mod:`.schema`): a local file ages with the code rather than breaking on
it.
"""
from __future__ import annotations

from sqlalchemy import event

from .._repository import build
from . import migrations, orm, schema


def _enable_foreign_keys(engine) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection, _record) -> None:  # pragma: no cover
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _create_schema(engine) -> None:
    """Make the file match this build: run the migrations, then prove the result.

    ``create_all`` alone was the bug. It creates a table that is missing and silently
    ignores one that already exists, so a file written by an earlier version kept that
    version's columns and the next write failed on a constraint the code had stopped
    satisfying. Migrations are the answer to that, and ``check_shape`` then proves the
    migration did what it said — the ORM and the file agree, or we refuse to start.
    """
    with engine.begin() as connection:
        migrations.upgrade(connection=connection)
    schema.check_shape(engine)


_repo = build(
    orm, name="sqlite",
    engine_kwargs={"connect_args": {"check_same_thread": False}},
    configure=_enable_foreign_keys,
    initialize=_create_schema)

SqliteProvider = _repo.Provider
SqliteUnitOfWork = _repo.UnitOfWork

__all__ = ["SqliteProvider", "SqliteUnitOfWork"]
