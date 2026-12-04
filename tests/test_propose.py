"""The reconciliation proposal: validated, and **recomputed here** — never trusted.

A model's arithmetic is never stored (the "no hard-coded totals" principle), so the
residual a proposal reports is always the engine's own sum of the accepted lines.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.compute import (PROBLEM_KINDS, ChangeLine,
                                                       build_proposal, change_lines)


def test_a_proposal_recomputes_the_residual_itself() -> None:
    proposal = build_proposal(
        required=Decimal("-15000"), existing=Decimal("0"),
        raw_lines=[{"label": "Real estate sold", "amount": "-15000"}],
        provider="stub")
    assert proposal.proposed_total() == Decimal("-15000")
    assert proposal.residual_after() == Decimal("0")
    assert proposal.ties()


def test_a_proposal_that_does_not_tie_says_so() -> None:
    proposal = build_proposal(
        required=Decimal("-15000"), existing=Decimal("-1000"),
        raw_lines=[{"label": "Sale", "amount": "-2000"}])
    assert proposal.residual_after() == Decimal("-12000")
    assert not proposal.ties()


def test_only_the_accepted_lines_count() -> None:
    proposal = build_proposal(
        required=Decimal("-10000"), existing=Decimal("0"),
        raw_lines=[{"label": "A", "amount": "-6000"},
                   {"label": "B", "amount": "-4000"}])
    assert proposal.ties()                                    # both: -10000
    assert proposal.residual_after([proposal.lines[0]]) == Decimal("-4000")
    assert not proposal.ties([proposal.lines[0]])             # one: residual -4000


def test_amounts_are_parsed_exactly_or_refused() -> None:
    proposal = build_proposal(
        required=Decimal("0"), existing=Decimal("0"),
        raw_lines=[{"label": "A", "amount": "$1,234.50"}])
    assert proposal.lines[0].amount == Decimal("1234.50")

    with pytest.raises(ValueError) as excinfo:
        build_proposal(required=Decimal("0"), existing=Decimal("0"),
                       raw_lines=[{"label": "A", "amount": "not a number"}])
    assert "not a number" in str(excinfo.value)


def test_a_line_needs_a_label() -> None:
    with pytest.raises(ValueError) as excinfo:
        build_proposal(required=Decimal("0"), existing=Decimal("0"),
                       raw_lines=[{"amount": "-1"}])
    assert "label" in str(excinfo.value)


def test_a_reply_with_nothing_is_refused() -> None:
    with pytest.raises(ValueError) as excinfo:
        build_proposal(required=Decimal("0"), existing=Decimal("0"))
    assert "proposed nothing" in str(excinfo.value)


def test_problems_are_informational_and_named() -> None:
    proposal = build_proposal(
        required=Decimal("0"), existing=Decimal("0"),
        raw_problems=[{"kind": "mislabeled-row",
                       "detail": "KOHLS looks like a transfer", "reference": "KOHLS"}])
    assert not proposal.lines
    assert proposal.problems[0].kind == "mislabeled-row"
    assert proposal.problems[0].reference == "KOHLS"


def test_an_unknown_problem_kind_is_kept_as_other() -> None:
    proposal = build_proposal(
        required=Decimal("0"), existing=Decimal("0"),
        raw_problems=[{"kind": "who knows", "detail": "?"}])
    assert proposal.problems[0].kind == "other"
    assert "mislabeled-row" in PROBLEM_KINDS


def test_change_lines_are_the_compute_input() -> None:
    accepted = change_lines(build_proposal(
        required=Decimal("0"), existing=Decimal("0"),
        raw_lines=[{"label": "A", "amount": "-1"}]).lines)
    assert accepted == [ChangeLine("A", Decimal("-1"))]


def test_a_disposal_line_parses_its_net_sale_price() -> None:
    proposal = build_proposal(
        required=Decimal("-15000"), existing=Decimal("0"),
        raw_lines=[{"label": "House sold", "amount": "-15000",
                    "sale_price": "$15,000"}])
    assert proposal.lines[0].sale_price == Decimal("15000")
    assert change_lines(proposal.lines)[0].sale_price == Decimal("15000")
    # a line that is not a sale carries no price
    plain = build_proposal(required=Decimal("0"), existing=Decimal("0"),
                           raw_lines=[{"label": "Funds in", "amount": "1"}])
    assert plain.lines[0].sale_price is None


def test_a_line_may_explain_an_account_by_its_id_or_its_name() -> None:
    """So the model can propose an investment's movement, not only a free amount."""
    lookups = {"acc-1": "acc-1", "vanguard brokerage": "acc-1"}
    by_id = build_proposal(
        required=Decimal("0"), existing=Decimal("0"),
        raw_lines=[{"label": "Funds in", "amount": "500", "account_id": "acc-1"}],
        account_ids=lookups)
    by_name = build_proposal(
        required=Decimal("0"), existing=Decimal("0"),
        raw_lines=[{"label": "Funds in", "amount": "500",
                    "account": "Vanguard Brokerage"}],
        account_ids=lookups)
    assert by_id.lines[0].account_id == "acc-1"
    assert by_name.lines[0].account_id == "acc-1"
    # and it survives into the compute input, where it replaces the calculated line
    assert change_lines(by_id.lines)[0].account_id == "acc-1"


def test_a_line_naming_an_account_that_is_not_one_is_refused() -> None:
    with pytest.raises(ValueError) as excinfo:
        build_proposal(required=Decimal("0"), existing=Decimal("0"),
                       raw_lines=[{"label": "A", "amount": "1",
                                   "account_id": "nobody"}],
                       account_ids={"acc-1": "acc-1"})
    assert "not one of this case's accounts" in str(excinfo.value)


def test_a_line_with_no_account_is_a_free_amount() -> None:
    proposal = build_proposal(
        required=Decimal("0"), existing=Decimal("0"),
        raw_lines=[{"label": "Sale", "amount": "1", "account_id": None}],
        account_ids={"acc-1": "acc-1"})
    assert proposal.lines[0].account_id is None
