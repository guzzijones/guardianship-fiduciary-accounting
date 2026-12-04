"""Ask a model to reconcile the report: find the problems, suggest the fix.

The model is given the report's **aggregates** *and* the categorized ledger **rows**
(redacted), and answers with the Part IV *changes* that would explain the movement
plus the rows or labels it thinks are wrong. It proposes; the engine recomputes
every figure (:mod:`..compute.propose`) and you confirm. A remote endpoint needs an
explicit opt-in, exactly as reading a statement does, because the ledger leaves the
machine.
"""
from __future__ import annotations

import json
import urllib.error
from decimal import Decimal
from typing import Any, Mapping, Sequence

from ..categorize.fingerprint import redact
from ..compute.candidates import candidate_changes
from ..compute.parts import LedgerEntry
from ..compute.propose import (ReconciliationProposal, ReconciliationUnavailable,
                               build_proposal)
from ..compute.report import Report
from ..domain import Account
from .client import ModelClient, model_from_env

# How many ledger rows go in the request. A year is several hundred rows, and the
# whole ledger does not fit every endpoint's patience; the rows are chosen by
# materiality (largest amounts first, because those are what an unexplained
# movement is made of) and the prompt says how many were left out — so the model
# never reasons over a silently partial ledger.
ROW_LIMIT = 250

# A reconciliation is a handful of lines and problems, so the reply is small. The
# cap is what stops a model that does not stop itself from generating until the
# socket times out; sized well above the honest answer, and well below "forever".
RECONCILE_MAX_TOKENS = 1024


def _system_prompt() -> str:
    return (
        "You reconcile an annual fiduciary (guardianship) accounting report.\n"
        "The report must satisfy: beginning + income - disbursements + changes = "
        "ending. The 'changes' (Part IV) are the movements the ledger cannot show — "
        "an asset sale, funds transferred in from outside the estate, a market-value "
        "move. Your job: explain the residual and flag anything that looks wrong.\n\n"
        "The identity's figures are already consistent — do not recompute them:\n"
        "  required_changes = ending - beginning - income + disbursements\n"
        "  residual = required_changes - explained_total\n"
        "'part_i' lists the estate's assets, each with its movement. 'part_iv_lines' "
        "is what Part IV already explains: the calculated change of an investment "
        "account (kind 'asset'), and any hand-entered line (kind 'entered'). Do not "
        "propose any of those again. 'candidate_changes' are lines the engine worked "
        "out for you — an asset with no line of its own, at its movement. Confirm the "
        "real ones (they are ready to use, sign and all) and reject any that do not "
        "belong.\n\n"
        "A cash account has no line: its movement is already income and disbursements. "
        "Never propose a line for one. Propose a line only for a change Part IV does "
        "not yet show — an asset with no line of its own (a real estate sale), or money "
        "entering or leaving the estate from outside (a transfer from an account that "
        "is not in 'part_i'). A movement between two accounts that are both in "
        "'part_i' is internal: it cancels and is NOT a change.\n\n"
        "Money leaving the estate is negative, money coming in is positive. A line that "
        "names an account_id replaces that account's calculated line, so it moves the "
        "total by (amount - that account's movement); a line with no account adds its "
        "full amount. A line for a disposal also carries 'sale_price' — the sale price "
        "less selling costs, which the report prints beside the increase/(decrease). "
        "The lines must reach the residual. If no fair movement can, the residual is a "
        "symptom, not something to absorb: a ledger row is probably mislabeled — flag "
        "it and say so, do not invent a line.\n\n"
        "Flag what is wrong, above all a ledger row whose type looks wrong: an expense "
        "that is really a transfer between two accounts that are both in 'part_i' (it "
        "overstates disbursements). Name the row by a short piece of its description in "
        "'reference'.\n\n"
        "Respond with ONLY a JSON object:\n"
        '{"lines":[{"label":<string>,"amount":<number>,"rationale":<string>,'
        '"account_id":<an account_id from part_i, or null>,'
        '"sale_price":<net sale price for a disposal, or null>}],\n'
        ' "problems":[{"kind":'
        '"mislabeled-row|unregistered-counterparty|missing-change|'
        'unexplained-movement|other",'
        '"detail":<string>,"reference":<description substring or null>}],\n'
        ' "explanation":<string>,"confidence":<0..1>}\n'
        "A 'reference' is a short piece of a ledger description, so the reader can "
        "find the rows you mean."
    )


def _account_lookups(accounts: Sequence[Account],
                     ) -> tuple[dict[str, str], dict[str, str]]:
    """Two maps from the case's accounts: id -> name, and a key -> id.

    The second is what a reply is resolved through: a line may name an account by
    its id (what ``part_i`` carries) or by its name, and anything else is refused
    rather than silently taken as a free amount.
    """
    names = {account.id: account.display_name for account in accounts}
    keys: dict[str, str] = {}
    for account in accounts:
        keys[account.id] = account.id
        keys[account.display_name.casefold()] = account.id
        keys[account.label.casefold()] = account.id
    return names, keys


def _material_rows(ledger: Sequence[LedgerEntry], limit: int,
                   ) -> tuple[list[dict[str, Any]], int]:
    """The rows to show: the most material, chronologically, plus how many were left.

    Materiality is by absolute amount — the big movers are what a reconciliation
    turns on — and the prompt is told the count that was omitted.
    """
    if len(ledger) <= limit:
        kept = list(ledger)
        omitted = 0
    else:
        kept = sorted(ledger, key=lambda e: (-abs(e.transaction.amount),
                                             e.transaction.id))[:limit]
        omitted = len(ledger) - len(kept)
    rows = [{
        "date": entry.transaction.date.isoformat(),
        "description": redact(entry.transaction.description),
        "amount": str(entry.transaction.amount),
        "type": entry.categorization.tx_type.value,
        "income_class": (entry.categorization.income_class.value
                         if entry.categorization.income_class else None),
        "account": entry.account.label,
    } for entry in kept]
    rows.sort(key=lambda row: (row["date"], row["description"]))
    return rows, omitted


def _explained_total(report: Report) -> Decimal:
    """What the report already accounts for: its calculated **and** entered lines.

    The Summary's ``required_changes`` and the residual are the report's own derived
    figures, and ``residual = required_changes - explained_total``. Sending an
    ``explained_total`` that leaves out the calculated investment lines (as this once
    did) makes the three numbers disagree — and a model handed figures it cannot
    reconcile invents a line to close the gap.
    """
    return report.part_iv.total - report.part_iv.residual


def _figures(report: Report, ledger: Sequence[LedgerEntry],
             names: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The aggregates sent to the model — the report's own derived figures.

    ``names`` maps ``account_id`` to the account's name, so a Part I line can be
    named by the model in a way a person reading the reply would recognise.
    """
    names = names or {}
    rows, omitted = _material_rows(ledger, ROW_LIMIT)
    return {
        "identity": {
            "beginning": str(report.part_i.beginning),
            "ending": str(report.part_i.ending),
            "income": str(report.part_iii.income_total),
            "disbursements": str(report.part_iii.disbursement_total),
            "required_changes": str(report.part_iv.total),
            "explained_total": str(_explained_total(report)),
            "residual": str(report.residual),
        },
        "part_i": [{"category": valuation.category,
                    "beginning": str(valuation.beginning),
                    "ending": str(valuation.ending),
                    # The movement, worked out here so the model never does arithmetic.
                    "change": str(valuation.ending - valuation.beginning),
                    "account_id": valuation.account_id,
                    "account": names.get(valuation.account_id or "")}
                   for valuation in report.inputs.valuations],
        "part_iv_lines": [{"label": line.label, "amount": str(line.amount),
                           "kind": line.kind, "account_id": line.account_id,
                           "sale_price": (str(line.sale_price)
                                          if line.sale_price is not None else None)}
                          for line in report.part_iv.lines if not line.is_residual],
        # Lines the engine worked out itself, ready for the model to confirm rather
        # than invent. The arithmetic is exact; the judgement stays with the model.
        "candidate_changes": [
            {"label": candidate.label, "amount": str(candidate.amount),
             "reason": candidate.reason}
            for candidate in candidate_changes(
                valuations=report.inputs.valuations,
                explained=[line.label for line in report.part_iv.lines
                           if not line.is_residual])],
        "income_by_class": [
            {"income_class": line.income_class.value, "amount": str(line.amount)}
            for line in report.part_iii.income],
        "disbursements_by_account": [
            {"account": line.name, "amount": str(line.amount)}
            for line in report.part_iii.disbursements],
        "ledger_rows": rows,
        "ledger_rows_omitted": omitted,
    }


class LlmReconciler:
    """Proposes a reconciliation with an OpenAI-compatible model."""

    name = "llm"

    def __init__(self, client: ModelClient, *, allow_remote: bool = False,
                 temperature: float = 0.0) -> None:
        self._client = client
        self._allow_remote = allow_remote
        self._temperature = temperature

    def propose(self, report: Report, ledger: Sequence[LedgerEntry],
                accounts: Sequence[Account] = (),
                ) -> ReconciliationProposal:
        if not self._allow_remote and not self._client.is_local:
            raise ReconciliationUnavailable(
                "%s is not on this machine: reconciling sends the report's figures "
                "and ledger rows there" % self._client.endpoint)
        names, account_ids = _account_lookups(accounts)
        messages = [
            {"role": "system", "content": _system_prompt()},
            {"role": "user",
             "content": json.dumps(_figures(report, ledger, names))},
        ]
        try:
            reply = self._client.chat_json(messages, temperature=self._temperature,
                                           max_tokens=RECONCILE_MAX_TOKENS)
        except TimeoutError as exc:
            raise ReconciliationUnavailable(
                "the model did not answer in time: a slow endpoint may need a longer "
                "model timeout, and a reply that never ends is capped by the model "
                "token setting: %s" % exc) from exc
        except (urllib.error.URLError, KeyError, ValueError, OSError) as exc:
            raise ReconciliationUnavailable(
                "the model could not answer: %s" % exc) from exc

        return build_proposal(
            required=report.part_iv.total,
            existing=_explained_total(report),
            raw_lines=reply.get("lines") or (),
            raw_problems=reply.get("problems") or (),
            explanation=reply.get("explanation") or "",
            provider=self._client.endpoint,
            account_ids=account_ids)


def build_reconciler(*, allow_remote: bool = False) -> LlmReconciler:
    """A reconciler for the configured endpoint (the entry-point style factory)."""
    return LlmReconciler(model_from_env(), allow_remote=allow_remote)


__all__ = ["ROW_LIMIT", "RECONCILE_MAX_TOKENS", "LlmReconciler", "build_reconciler"]
