"""An LLM-backed categorization provider.

This is the "send the tail to a model" path. The transport lives in
:mod:`..llm`; this module owns only the prompt, and the mapping from a model reply
to a :class:`Categorization`. Providers receive a **redacted** :class:`TxContext`,
plus the estate's account roster, so the model can tell a cross-bank transfer from
a real disbursement.
"""
from __future__ import annotations

import json
import urllib.error
from typing import Any, Iterable, Sequence

from ..domain import (Account, Categorization, IncomeClass, Provenance, TxType)
from ..llm import ModelClient, model_from_env
from .provider import TxContext

# How many transactions to send the model per request.
DEFAULT_BATCH_SIZE = 40
# Confidence to assume when the model omits one (or returns a non-number).
DEFAULT_LABEL_CONFIDENCE = 0.5

_INCOME_CLASSES = ", ".join(c.value for c in IncomeClass)


def _roster_line(account: Account) -> str:
    """One roster entry — "Ally Bank x0505 (savings)". Institution and last four
    are optional metadata, so either may be missing."""
    parts = [account.institution] if account.institution else []
    if account.number_last4:
        parts.append("x%s" % account.number_last4)
    label = " ".join(parts) or account.label
    return "%s (%s)" % (label, account.kind.value)


def _system_prompt(roster: Sequence[str]) -> str:
    accounts = "\n".join("- " + line for line in roster) if roster else "- (none known)"
    return (
        "You label bank/brokerage transactions for an annual fiduciary "
        "(guardianship) accounting report. For each transaction choose:\n"
        "  income   — money received by the estate\n"
        "  expense  — money paid out to a third party (a real disbursement)\n"
        "  transfer — a movement between two accounts of the same estate (or ward)\n"
        "  none     — internal activity to exclude (e.g. reinvestment, sweep)\n\n"
        "Accounts of this estate (institution, last 4, kind):\n"
        f"{accounts}\n\n"
        "Guidance:\n"
        "- A payment to a merchant, biller, or unrelated person is an expense.\n"
        "- A movement between two accounts in the list above is a transfer, EVEN IF "
        "the counterparty bank differs from the account's own bank.\n"
        "- A transfer going anywhere NOT in the list above is money leaving the "
        "estate: answer expense with transfer_expense=true. Include a transfer to a "
        "person with no account number in this category.\n"
        f"- For income, set income_class to one of: {_INCOME_CLASSES}.\n"
        "- If you genuinely cannot tell, set unknown=true and explain why.\n\n"
        "Respond with ONLY a JSON object:\n"
        '{"labels":[{"index":<int>,"type":"income|expense|transfer|none",'
        '"income_class":<string|null>,"payee":<string|null>,'
        '"purpose":<string|null>,"transfer_expense":<bool>,'
        '"counterparty":<string|null>,"confidence":<0..1>,'
        '"unknown":<bool>,"rationale":<string>}]}'
    )


def _chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _label_to_categorization(label: dict[str, Any]) -> Categorization:
    unknown = bool(label.get("unknown"))
    if unknown:
        return Categorization(
            tx_type=TxType.NONE, provenance=Provenance.PROVIDER, confidence=0.0,
            payee=label.get("counterparty") or label.get("payee"),
            rationale="model flagged as unknown: %s" % (label.get("rationale") or ""))

    raw_type = label.get("type")
    try:
        tx_type = TxType(raw_type) if raw_type else TxType.NONE
    except ValueError:
        tx_type = TxType.NONE

    income_class = None
    if label.get("income_class"):
        try:
            income_class = IncomeClass(label["income_class"])
        except ValueError:
            income_class = None

    confidence = label.get("confidence")
    if not isinstance(confidence, (int, float)):
        confidence = DEFAULT_LABEL_CONFIDENCE
    confidence = max(0.0, min(1.0, float(confidence)))

    return Categorization(
        tx_type=tx_type,
        income_class=income_class,
        transfer_expense=bool(label.get("transfer_expense")),
        payee=label.get("payee") or label.get("counterparty"),
        purpose=label.get("purpose"),
        provenance=Provenance.PROVIDER,
        confidence=confidence,
        rationale=label.get("rationale"),
    )


def _unknown(reason: str) -> Categorization:
    return Categorization(
        tx_type=TxType.NONE, provenance=Provenance.PROVIDER, confidence=0.0,
        rationale=reason)


class LlmCategorizationProvider:
    """Labels batches of transactions with an OpenAI-compatible model."""

    name = "llm"

    def __init__(self, client: ModelClient,
                 *, batch_size: int = DEFAULT_BATCH_SIZE,
                 temperature: float = 0.0) -> None:
        self._client = client
        self._batch_size = max(1, batch_size)
        self._temperature = temperature
        self._roster: list[str] = []

    def set_accounts(self, accounts: Sequence[Account]) -> None:
        self._roster = [_roster_line(a) for a in accounts]

    def propose(self, ctx: TxContext) -> Categorization:
        return self.propose_many([ctx])[0]

    def propose_many(self, contexts: Sequence[TxContext]) -> list[Categorization]:
        contexts = list(contexts)
        results: list[Categorization] = []
        for chunk in _chunks(contexts, self._batch_size):
            results.extend(self._label_chunk(chunk))
        return results

    def _label_chunk(self, contexts: list[TxContext]) -> list[Categorization]:
        messages = [
            {"role": "system", "content": _system_prompt(self._roster)},
            {"role": "user", "content": json.dumps([
                {"index": i, "description": ctx.description,
                 "amount": str(ctx.amount), "account_kind": ctx.account_kind}
                for i, ctx in enumerate(contexts)
            ])},
        ]
        try:
            response = self._client.chat_json(messages, temperature=self._temperature)
        except (urllib.error.URLError, KeyError, ValueError, OSError) as exc:
            return [_unknown("llm call failed: %s" % exc) for _ in contexts]

        by_index: dict[int, Categorization] = {}
        for label in response.get("labels", []):
            if isinstance(label, dict) and isinstance(label.get("index"), int):
                by_index[label["index"]] = _label_to_categorization(label)

        return [by_index.get(i) or _unknown("model returned no label")
                for i in range(len(contexts))]


def build_llm_provider() -> LlmCategorizationProvider:
    """Entry-point / registry factory, configured from the environment."""
    return LlmCategorizationProvider(model_from_env())
