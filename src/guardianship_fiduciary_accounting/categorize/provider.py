"""The categorization-provider plugin API.

The library ships no LLM. A provider is any object satisfying
:class:`CategorizationProvider`; LLM-backed providers are separate packages
advertised via the ``gfa.categorizers`` entry point. Providers are consulted
**only** on a fingerprint cache-miss, and only with a redacted
:class:`TxContext` unless the caller explicitly opts out.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, Sequence, runtime_checkable

from ..domain import Account, Categorization, Transaction


@dataclass(frozen=True)
class TxContext:
    """The minimal, redacted view of a transaction handed to a provider."""

    description: str
    amount: Decimal
    account_kind: str
    account_institution: str | None = None
    # Whether the description names an account that **is** in the estate's
    # registry, resolved by the caller from the masked account number. This is what
    # separates an internal movement from money leaving the estate: there is no
    # stored ownership to consult, so a destination that is not registered — or not
    # identifiable at all — counts as leaving.
    counterparty_registered: bool = False

    @classmethod
    def from_transaction(
        cls,
        tx: Transaction,
        account: Account,
        *,
        redact_description: bool = True,
    ) -> "TxContext":
        from .fingerprint import redact

        desc = redact(tx.description) if redact_description else tx.description
        return cls(
            description=desc,
            amount=tx.amount,
            account_kind=account.kind.value,
            account_institution=account.institution,
        )


@runtime_checkable
class CategorizationProvider(Protocol):
    name: str

    def propose(self, ctx: TxContext) -> Categorization:
        """Return a proposed categorization. Must not be treated as final."""
        ...


@runtime_checkable
class BatchCategorizationProvider(Protocol):
    """A provider that can label many rows per call (e.g. a model).

    Implemented *in addition to* :class:`CategorizationProvider`, so the service
    can amortise one model call across a whole batch.
    """

    name: str

    def set_accounts(self, accounts: Sequence[Account]) -> None:
        """Receive the estate's account roster before labeling (optional)."""
        ...

    def propose_many(self, contexts: Sequence[TxContext]) -> Sequence[Categorization]:
        """Label a batch; the result is aligned 1:1 with ``contexts``."""
        ...


__all__ = ["TxContext", "CategorizationProvider", "BatchCategorizationProvider"]
