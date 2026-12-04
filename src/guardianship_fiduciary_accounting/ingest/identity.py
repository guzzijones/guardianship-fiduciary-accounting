"""A stable id for one statement row, so re-importing is idempotent.

Reading the same statement twice must not double the ledger. Every row therefore
carries an id derived from what the row *says*, and an import skips an id it
already holds. The basis is the account, the date, the amount and the description
— all of which the engine took from the file itself, so the id does not depend on
a model's phrasing.
"""
from __future__ import annotations

import hashlib

# Ids are truncated SHA-1 hex: 24 chars = 96 bits, unique enough per account while
# short enough to key on.
ROW_ID_HEX_LENGTH = 24


def row_fingerprint(*parts: object) -> str:
    """A stable id from a row's parts."""
    basis = "|".join(str(part) for part in parts)
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:ROW_ID_HEX_LENGTH]


class Fingerprinter:
    """Assigns a stable, unique id to each row as it is read.

    Statements do contain genuinely identical rows (same date, same amount, same
    memo — a repeated scheduled payment, say). Those must all be loaded, so an
    occurrence index is appended. The first occurrence keeps the bare id, so adding
    a duplicate to a later statement does not change an earlier row's identity.
    """

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    def next(self, *parts: object) -> str:
        base = row_fingerprint(*parts)
        index = self._counts.get(base, 0)
        self._counts[base] = index + 1
        return base if index == 0 else "%s-%d" % (base, index)


__all__ = ["Fingerprinter", "ROW_ID_HEX_LENGTH", "row_fingerprint"]
