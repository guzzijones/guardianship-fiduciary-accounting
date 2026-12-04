"""Independent recompute of a filed report (Phase 5).

This deliberately does **not** call the compute package: it re-derives the
income and disbursement totals from the categorized ledger with its own
summation, then checks the report payload's internal identities and its
reconciliation against the ledger. Sharing the compute code would make the
verification circular — the whole point is a second derivation.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Sequence

from ..compute import LedgerEntry
from ..domain import LiabilityKind, TxType
from .result import Check

# Statement dates and the reporting period do not line up exactly, and figures
# are rounded to cents; the un-explained remainder must stay small. Held here
# independently of the compute layer's own constant.
RESIDUAL_TOLERANCE = Decimal("100.00")

ZERO = Decimal("0")
HALF_CENT = Decimal("0.005")


def _money(value: Any) -> Decimal:
    return Decimal(str(value))


def _close(got: Decimal, expected: Decimal, tolerance: Decimal = HALF_CENT) -> bool:
    return abs(got - expected) <= tolerance


def recompute_totals(ledger: Sequence[LedgerEntry]) -> tuple[Decimal, Decimal]:
    """Income and (positive) disbursements, summed straight from the ledger."""
    income = ZERO
    expenses = ZERO
    for entry in ledger:
        if entry.categorization.tx_type is TxType.INCOME:
            income += entry.transaction.amount
        elif entry.categorization.tx_type is TxType.EXPENSE:
            expenses += entry.transaction.amount
    return income, -expenses


def _expect(name: str, got: Decimal, expected: Decimal) -> Check:
    ok = _close(got, expected)
    return Check(name, ok, "" if ok else "got %s, expected %s" % (got, expected))


def check_report(payload: Mapping[str, Any], ledger: Sequence[LedgerEntry],
                 tolerance: Decimal = RESIDUAL_TOLERANCE) -> list[Check]:
    """Recompute and assert; returns the (possibly failing) checks."""
    part_i = payload["part_i"]
    # A snapshot filed before Part II (or the mortgage columns) existed is still an
    # immutable artifact: it is read with the same defaults the absent section means,
    # and it fails the "answered" check below rather than raising KeyError.
    part_ii = payload.get("part_ii") or {}
    part_iii = payload["part_iii"]
    part_iv = payload["part_iv"]
    summary = payload["summary"]
    checks: list[Check] = []

    # 0. Part II is answered and its lines add up. It is **not** re-derived from the
    #    ledger — a stated debt has no ledger to recompute against — so the most this
    #    can prove is that the total is the sum of the rows, and that somebody
    #    answered the section at all. A filed "0.00" with no answer behind it is the
    #    failure this check exists for. The answer is re-derived from the rows and the
    #    date, never read off the report's own `answered` flag.
    liabilities = [_money(line["balance"]) for line in part_ii.get("lines") or []]
    answered = bool(part_ii.get("lines")) or part_ii.get("reviewed_at") is not None
    checks.append(Check(
        "Part II was answered (a debt, or a confirmed none)", answered,
        "" if answered
        else "no liabilities and no reviewed_at — nobody answered Part II"))
    checks.append(_expect(
        "Part II lines sum to the total",
        sum(liabilities, ZERO), _money(part_ii.get("total", ZERO))))
    checks.append(Check(
        "Part II balances are not negative",
        all(balance >= ZERO for balance in liabilities),
        "" if all(balance >= ZERO for balance in liabilities)
        else "a debt stated as a negative balance"))
    # Every row must say what it is and where it goes: an unlabelled debt cannot be
    # printed under A–D, and a blank description would leave the court a number with
    # no borrower. The kinds are the form's, so an unknown one is a storage bug.
    described = all((line.get("description") or "").strip()
                    for line in part_ii.get("lines") or [])
    checks.append(Check("every liability names its debt", described,
                        "" if described else "a liability with no description"))
    kinds = {kind.value for kind in LiabilityKind}
    known = all(line["kind"] in kinds for line in part_ii.get("lines") or [])
    checks.append(Check("every liability has one of the form's sections", known,
                        "" if known else "a liability with an unknown kind"))

    # 1. the ledger recomputes to the filed income / disbursements
    income, disbursements = recompute_totals(ledger)
    checks.append(_expect("income equals the ledger recompute",
                          _money(part_iii["income_total"]), income))
    checks.append(_expect("disbursements equal the ledger recompute",
                          _money(part_iii["disbursement_total"]), disbursements))

    # 2. each part's lines sum to its stated total
    checks.append(_expect(
        "Part III-A lines sum to the income total",
        sum((_money(line["amount"]) for line in part_iii["income"]), ZERO),
        _money(part_iii["income_total"])))
    checks.append(_expect(
        "Part III-B lines sum to the disbursement total",
        sum((_money(line["amount"]) for line in part_iii["disbursements"]), ZERO),
        _money(part_iii["disbursement_total"])))
    checks.append(_expect(
        "Part I lines sum to the grand beginning",
        sum((_money(line["beginning"]) for line in part_i["lines"]), ZERO),
        _money(part_i["beginning"])))
    checks.append(_expect(
        "Part I lines sum to the grand ending",
        sum((_money(line["ending"]) for line in part_i["lines"]), ZERO),
        _money(part_i["ending"])))

    # 2b. Part I.A's mortgages are stated beside the estate, so they have their own
    #     identities — and one that could quietly become a deduction: the Summary
    #     total is checked against Part I's *gross* ending below, so a mortgage that
    #     was subtracted would fail there.
    mortgages = [line for line in part_i["lines"]
                 if (line.get("lender")
                     or line.get("mortgage_beginning") is not None
                     or line.get("mortgage_ending") is not None)]
    stated = [_money(line["mortgage_%s" % side])
              for line in mortgages
              for side in ("beginning", "ending")
              if line.get("mortgage_%s" % side) is not None]
    named = all((line.get("lender") or "").strip() for line in mortgages)
    checks.append(Check(
        "Part I mortgages are not negative",
        all(amount >= ZERO for amount in stated),
        "" if all(amount >= ZERO for amount in stated)
        else "a mortgage balance stated as a negative amount"))
    checks.append(Check(
        "every mortgage names its lender", named,
        "" if named else "a mortgage balance with no lender named"))
    for side in ("beginning", "ending"):
        checks.append(_expect(
            "Part I mortgages sum to the %s total" % side,
            sum((_money(line["mortgage_%s" % side]) for line in mortgages
                 if line.get("mortgage_%s" % side) is not None), ZERO),
            _money(part_i.get("mortgage_%s" % side, ZERO))))

    # 3. Part IV ties: total == the changes the Summary needs; residual balances
    beginning = _money(part_i["beginning"])
    ending = _money(part_i["ending"])
    required = ending - beginning - income + disbursements
    checks.append(_expect("Part IV total equals the required changes",
                          _money(part_iv["total"]), required))
    explained = sum((_money(line["amount"]) for line in part_iv["lines"]
                     if not line["is_residual"]), ZERO)
    checks.append(_expect("Part IV residual balances the explained changes",
                          _money(part_iv["residual"]), required - explained))
    within = abs(_money(part_iv["residual"])) <= tolerance
    checks.append(Check("Part IV residual is within tolerance", within,
                        "residual %s (tolerance %s)" % (part_iv["residual"], tolerance)))

    # 4. the Summary identity: beginning + income - disbursements + changes == ending
    #    Part II deliberately does not appear: the form states debts without deducting
    #    them, so the last check also guards against a later "fix" that subtracts them.
    total = (_money(summary["beginning"]) + _money(summary["income"])
             - _money(summary["disbursements"]) + _money(summary["changes"]))
    checks.append(_expect("Summary total == beginning + income - disb + changes",
                          _money(summary["total"]), total))
    checks.append(_expect("Summary difference == 0",
                          _money(summary["difference"]), ZERO))
    checks.append(_expect("Summary total == Part I ending",
                          _money(summary["total"]), ending))

    # 5. the snapshot itself agrees it reconciled
    checks.append(Check("snapshot is flagged reconciled",
                        bool(payload.get("reconciled"))))
    return checks
