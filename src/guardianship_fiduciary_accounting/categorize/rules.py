"""The built-in ``rules`` categorization provider.

Deterministic pattern rules ported from the legacy ``build_2026.py``
(``classify_checking`` / ``classify_savings`` / ``classify_vanguard``), expressed
as data so they can be extended from a YAML file.

This is the only provider the core ships. It is fully offline and deterministic:
for a given :class:`TxContext` it always returns the same proposal.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from ..domain import (Categorization, IncomeClass, Provenance, TxType)
from .provider import CategorizationProvider, TxContext

_CHECKING_SAVINGS = ("checking", "savings", "money_market")

# Fallback rules are deliberately uncertain — each sits below ``LOW_CONFIDENCE``
# so their labels surface for review instead of passing quietly.
_FALLBACK_CONFIDENCE = 0.3           # nothing recognisable matched
_FALLBACK_EXPENSE_CONFIDENCE = 0.5  # only the amount's direction was a clue


@dataclass(frozen=True)
class Rule:
    """One deterministic pattern -> categorization mapping.

    Description matching is OR across ``any_prefixes`` and ``any_contains``
    (case-insensitive, whitespace-normalised). ``direction`` further constrains
    by amount sign: ``"income"`` requires a non-negative amount, ``"expense"`` a
    negative one. ``account_kinds`` scopes the rule (empty = any kind).
    """

    name: str
    tx_type: TxType
    income_class: IncomeClass | None = None
    transfer_expense: bool = False
    payee: str | None = None
    purpose: str | None = None
    confidence: float = 1.0
    rationale: str | None = None
    direction: str | None = None
    account_kinds: tuple[str, ...] = ()
    counterparty_registered: bool | None = None
    any_prefixes: tuple[str, ...] = ()
    any_contains: tuple[str, ...] = ()

    def matches(self, ctx: TxContext, description: str) -> bool:
        if self.account_kinds and ctx.account_kind not in self.account_kinds:
            return False
        if self.direction == "income" and ctx.amount < 0:
            return False
        if self.direction == "expense" and ctx.amount >= 0:
            return False
        if self.counterparty_registered is not None \
                and ctx.counterparty_registered != self.counterparty_registered:
            return False
        if not self.any_prefixes and not self.any_contains:
            return True
        return (any(description.startswith(p) for p in self.any_prefixes)
                or any(c in description for c in self.any_contains))


def _rule_dict(rule: Rule) -> dict:
    from dataclasses import asdict
    data = asdict(rule)
    data["tx_type"] = rule.tx_type.value
    data["income_class"] = rule.income_class.value if rule.income_class else None
    return data



DEFAULT_RULES: tuple[Rule, ...] = (
    # -- transfers out: leaving the estate (expense) vs internal --------------
    # The first rule fires only when the destination is NOT one of the estate's
    # registered accounts, so registering the ward's accounts is what keeps the
    # internal movements internal. Order matters: first match wins.
    Rule(
        name="transfer-out-unregistered",
        account_kinds=_CHECKING_SAVINGS, direction="expense",
        any_prefixes=("INTERNET TRANSFER TO",), counterparty_registered=False,
        tx_type=TxType.EXPENSE, transfer_expense=True,
        rationale="transfer to an account that is not the estate's — money leaving",
    ),
    Rule(
        name="transfer-out-own",
        account_kinds=_CHECKING_SAVINGS, direction="expense",
        any_prefixes=("INTERNET TRANSFER TO",),
        tx_type=TxType.TRANSFER,
        rationale="internal transfer between the estate's own accounts",
    ),
    # -- transfers in ---------------------------------------------------------
    Rule(
        name="transfer-in-own",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_prefixes=("INTERNET TRANSFER FROM",),
        tx_type=TxType.TRANSFER,
        rationale="internal transfer between own accounts",
    ),
    Rule(
        name="vanguard-sale-transfer",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_contains=("VANGUARD SELL INVESTMENT",),
        tx_type=TxType.TRANSFER,
        rationale="proceeds transferred in from Vanguard",
    ),
    # -- income ---------------------------------------------------------------
    Rule(
        name="interest",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_prefixes=("INTEREST PAID",),
        tx_type=TxType.INCOME, income_class=IncomeClass.INTEREST,
    ),
    Rule(
        name="social-security",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_prefixes=("SSA",), any_contains=("XXSOC SEC",),
        tx_type=TxType.INCOME, income_class=IncomeClass.SOCIAL_SECURITY,
    ),
    Rule(
        name="pension",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_contains=("FIDELITY AND GUA", "TRANSAMERICA RET"),
        tx_type=TxType.INCOME, income_class=IncomeClass.PENSION,
    ),
    Rule(
        name="echeck-deposit",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_prefixes=("ECHECK DEPOSIT",),
        tx_type=TxType.INCOME, income_class=IncomeClass.CHECK,
    ),
    Rule(
        name="atm-fee-reimbursement",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_prefixes=("ATM FEE REIMBURSEMENT",),
        tx_type=TxType.INCOME, income_class=IncomeClass.REIMBURSEMENT,
    ),
    Rule(
        name="amazon-refund",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_contains=("AMAZON",),
        tx_type=TxType.INCOME, income_class=IncomeClass.REFUND,
    ),
    Rule(
        name="flp-distribution",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        any_contains=("EXAMPLE FAMILY LIMITED PARTNERS",),
        tx_type=TxType.INCOME, income_class=IncomeClass.FLP,
        payee="Example Family Limited Partners",
    ),
    # -- fallbacks (low confidence -> worth a look) --------------------------
    Rule(
        name="deposit-default",
        account_kinds=_CHECKING_SAVINGS, direction="income",
        tx_type=TxType.INCOME, income_class=IncomeClass.REFUND,
        confidence=_FALLBACK_CONFIDENCE,
        rationale="unrecognized deposit — please review",
    ),
    Rule(
        name="expense-default",
        account_kinds=_CHECKING_SAVINGS, direction="expense",
        tx_type=TxType.EXPENSE, confidence=_FALLBACK_EXPENSE_CONFIDENCE,
        rationale="unrecognized withdrawal — please review",
    ),
    # -- vanguard (transaction type in the description) -----------------------
    Rule(
        name="vanguard-dividend",
        account_kinds=("brokerage",), any_contains=("DIVIDEND",),
        tx_type=TxType.INCOME, income_class=IncomeClass.DIVIDEND,
    ),
    Rule(
        name="vanguard-capital-gain",
        account_kinds=("brokerage",), any_contains=("CAPITAL GAIN",),
        tx_type=TxType.INCOME, income_class=IncomeClass.CAPITAL_GAIN,
    ),
    Rule(
        name="vanguard-transfer",
        account_kinds=("brokerage",),
        any_contains=("WITHDRAWAL", "TRANSFER (INCOMING)", "TRANSFER (OUTGOING)"),
        tx_type=TxType.TRANSFER,
    ),
    Rule(
        name="vanguard-internal",
        account_kinds=("brokerage",),
        any_contains=("REINVESTMENT", "SWEEP"), tx_type=TxType.NONE,
        rationale="internal reinvestment / sweep — excluded",
    ),
    Rule(
        name="brokerage-default",
        account_kinds=("brokerage",), tx_type=TxType.NONE,
        confidence=_FALLBACK_CONFIDENCE,
        rationale="unrecognized brokerage activity — please review",
    ),
)


def load_rules(path: str | Path) -> tuple[Rule, ...]:
    """Load extra rules from a YAML file (prepended, so they win over defaults)."""
    import yaml

    raw = yaml.safe_load(Path(path).read_text()) or {}
    entries = raw.get("rules", raw if isinstance(raw, list) else [])
    rules = []
    for entry in entries:
        rules.append(Rule(
            name=entry["name"],
            tx_type=TxType(entry["type"]),
            income_class=IncomeClass(entry["income_class"]) if entry.get("income_class") else None,
            transfer_expense=bool(entry.get("transfer_expense", False)),
            payee=entry.get("payee"),
            purpose=entry.get("purpose"),
            confidence=float(entry.get("confidence", 1.0)),
            rationale=entry.get("rationale"),
            direction=entry.get("direction"),
            account_kinds=tuple(entry.get("account_kinds", ())),
            counterparty_registered=entry.get("counterparty_registered"),
            any_prefixes=tuple(entry.get("prefixes", ())),
            any_contains=tuple(entry.get("contains", ())),
        ))
    return tuple(rules)


class RulesProvider:
    """Deterministic, offline categorization provider."""

    name = "rules"

    def __init__(self, rules: Sequence[Rule] | None = None) -> None:
        self._rules: tuple[Rule, ...] = tuple(rules) if rules else DEFAULT_RULES

    @property
    def rules(self) -> tuple[Rule, ...]:
        return self._rules

    def propose(self, ctx: TxContext) -> Categorization:
        from .fingerprint import normalize

        description = normalize(ctx.description)
        for rule in self._rules:
            if rule.matches(ctx, description):
                return Categorization(
                    tx_type=rule.tx_type,
                    income_class=rule.income_class,
                    transfer_expense=rule.transfer_expense,
                    payee=rule.payee,
                    purpose=rule.purpose,
                    provenance=Provenance.RULE,
                    confidence=rule.confidence,
                    rationale=rule.rationale,
                )
        return Categorization(
            tx_type=TxType.NONE, provenance=Provenance.RULE, confidence=0.0,
            rationale="no rule matched")


def build_rules_provider() -> RulesProvider:
    """Entry-point factory (``gfa.categorizers``)."""
    return RulesProvider()
