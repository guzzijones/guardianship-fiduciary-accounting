"""Alembic's entry point for the SQLite store.

Two things are unusual here, and both follow from what this store is — a file the
application opens, not a server somebody administers:

* **The URL comes from the caller**, never from the ini file. Either the engine the
  application already has open (passed as ``config.attributes["connection"]``, the
  documented way to migrate a live engine) or a URL it was handed. A migration cannot
  reach a database the caller did not name.
* **``render_as_batch`` is on.** SQLite can only alter a few things in place, so
  Alembic recreates the table, copies the rows and swaps it. Without that, only the
  handful of changes SQLite happens to allow could ever be made — which is what this
  store was doing before, by hand.
"""
from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from guardianship_fiduciary_accounting.providers.sqlite import orm

target_metadata = orm.Base.metadata

_BATCH = True


def run_migrations_offline() -> None:
    """Emit SQL instead of running it (``alembic upgrade --sql``)."""
    context.configure(url=context.config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=_BATCH)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        migrate(connection)                    # the engine the caller already has
        return
    section = context.config.get_section(context.config.config_ini_section) or {}
    engine = engine_from_config(section, prefix="sqlalchemy.",
                                poolclass=pool.NullPool)
    try:
        with engine.connect() as own:
            migrate(own)
    finally:
        engine.dispose()


def migrate(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata,
                      render_as_batch=_BATCH)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
