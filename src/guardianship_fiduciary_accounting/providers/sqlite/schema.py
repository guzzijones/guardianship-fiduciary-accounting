"""Does the file on disk match the code?

The migrations (``.migrations``) are what *change* a file; this is what **checks**
that they did. After a migration run, and on every open, the live tables are compared
with the ORM, and a drift that would break the next write is refused by name rather
than surfacing from an INSERT:

* a table the code needs and the file lacks, or a column it needs and the table
  lacks — the write fails with "no such table" or "no such column";
* a ``NOT NULL`` column the code no longer fills — the write fails with "NOT NULL
  constraint failed", which is how the removal of the ownership field once surfaced:

      sqlite3.IntegrityError: NOT NULL constraint failed: accounts.owner

A harmless *nullable* leftover is left alone.

The check earns its place next to Alembic rather than duplicating it: a migration can
be wrong, forgotten, or written against a shape that has since changed, and this is
the assertion that says so — before the application writes anything.
"""
from __future__ import annotations

# ``PRAGMA table_info`` returns one row per column; this is the flag that matters.
_NOT_NULL = 3


def check_shape(engine) -> None:
    """Refuse a file whose shape would fail on the next write, naming the column."""
    from . import orm

    with engine.connect() as connection:
        for table in orm.Base.metadata.sorted_tables:
            live = {row[1]: row for row in _table_info(connection, table.name)}
            if not live:
                # The migrations run before this, so a table the code needs and the
                # file lacks means one did not do what it said — not something to
                # skip past and discover from a write.
                raise RuntimeError(_advice(
                    "your database has no %s table" % table.name,
                    "a table this build expects"))
            wanted = {column.name for column in table.columns}
            missing = sorted(wanted - set(live))
            if missing:
                raise RuntimeError(_advice(
                    "your database is missing %s"
                    % ", ".join("%s.%s" % (table.name, name) for name in missing),
                    "a column this build expects"))
            for name, row in sorted(live.items()):
                if name not in wanted and row[_NOT_NULL]:
                    raise RuntimeError(_advice(
                        "%s.%s is NOT NULL and this build no longer fills it"
                        % (table.name, name),
                        "a column this build has dropped"))


def _advice(problem: str, what: str) -> str:
    return (
        "%s, so the next write would fail.\n"
        "  %s is %s.\n"
        "  Either start with a fresh database file, or add a migration under\n"
        "  providers/sqlite/migrations/versions/ if the change is a deliberate one."
        % (problem, problem, what))


def _table_info(connection, table: str):
    # The table name comes from the ORM's metadata, never from user input.
    return connection.exec_driver_sql("PRAGMA table_info(%s)" % table).fetchall()


__all__ = ["check_shape"]
