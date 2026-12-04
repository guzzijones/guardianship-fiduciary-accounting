The SQLite store
================

There is **one** store: a local SQLite file, no server. The provider implements
the :doc:`repositories` Protocols over SQLAlchemy; the schema is created on first
use **and brought up to date** on every open, because a file written by an earlier
version must keep working. `Alembic` migrations bring it forward, and
:func:`~guardianship_fiduciary_accounting.providers.sqlite.schema.check_shape`
then refuses a file whose shape would still break the next write — naming the
table or column rather than failing later on a constraint.

A URL of another scheme is refused **by name**, never quietly replaced by a local
file.

.. automodule:: guardianship_fiduciary_accounting.providers
   :members: SqliteProvider, SqliteUnitOfWork
   :undoc-members:
   :show-inheritance:

The schema check
----------------

.. automodule:: guardianship_fiduciary_accounting.providers.sqlite.schema
   :members: check_shape

Migrations
----------

The store is migrated when the file is opened. Batch mode is used because SQLite
alters little in place; a file written *before* the migration history existed is
**adopted** — recognised from its shape, stamped at the matching revision, then
brought forward.

.. automodule:: guardianship_fiduciary_accounting.providers.sqlite.migrations
   :members: adopt, upgrade, downgrade, current, revision, config
