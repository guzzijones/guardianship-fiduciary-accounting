"""Storage providers.

A provider implements the Protocols in :mod:`..repositories` over its own ORM and
owns its own schema. There is **one** provider — SQLite — because the product is a
single-user terminal application on one machine: one file, no server, nothing to
administer.

The Protocols stay, and the conformance suite in ``tests/test_repository_contract``
still runs against them. That is deliberate: the application talks to the *seam*,
not to SQLite, so a second provider is a new package rather than a rewrite — which
is the only thing the second provider was ever buying us.
"""
from __future__ import annotations

from .sqlite import SqliteProvider, SqliteUnitOfWork

__all__ = ["SqliteProvider", "SqliteUnitOfWork"]
