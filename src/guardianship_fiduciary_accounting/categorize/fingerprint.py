"""Stable fingerprints and redaction for categorization.

The fingerprint is a *local* key: it deliberately keeps account-number digits so
that, e.g., transfers to two different payees never collide. Provider contexts
are redacted separately (:func:`redact`) before anything leaves the machine.
"""
from __future__ import annotations

import hashlib
import re

from ..domain import Account, Transaction

_WS = re.compile(r"\s+")

# 32 hex chars = 128 bits: short enough to type and print, wide enough that a
# collision is impossible at any realistic statement size.
_FINGERPRINT_HEX_LENGTH = 32


def normalize(description: str) -> str:
    """Case- and whitespace-normalise a description (digits preserved)."""
    return _WS.sub(" ", description).strip().upper()


def fingerprint_for(account: Account, tx: Transaction) -> str:
    """A stable key for ``(account kind, amount sign, description)``."""
    sign = "+" if tx.amount >= 0 else "-"
    basis = "|".join((account.kind.value, sign, normalize(tx.description)))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:_FINGERPRINT_HEX_LENGTH]


_SSN = re.compile(r"\b\d{3}-?\d{2}-?\d{4}\b")
_ACCT = re.compile(r"(?i)\b(?:x{3,}\d{3,}\d*|\d{6,})\b")


def redact(description: str) -> str:
    """Strip account numbers and SSNs before a description reaches a provider."""
    d = _SSN.sub("###-##-####", description)
    d = _ACCT.sub("x####", d)
    return normalize(d)


def fingerprint(description: str, account_kind: str, amount: float) -> str:
    """Lower-level helper when only raw fields are available."""
    sign = "+" if amount >= 0 else "-"
    basis = "|".join((account_kind, sign, normalize(description)))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:_FINGERPRINT_HEX_LENGTH]
