"""The AI reconciliation: the model proposes, the engine recomputes, you confirm.

The reconciler is driven with a scripted model (:mod:`model_stub`), so the suite
never touches a network — the same way the statement reader is tested.
"""
from __future__ import annotations

import json
import urllib.error
import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.compute import (ChangeLine, LedgerEntry,
                                                       ReconciliationUnavailable,
                                                       ReportInputs, compute_report,
                                                       investment_moves)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Categorization, Provenance,
                                                      Transaction, TxType,
                                                      Valuation)
from guardianship_fiduciary_accounting.llm.reconcile import LlmReconciler
from model_stub import StubModel


def _account() -> Account:
    return Account(id="a1", label="Ally Checking", institution="Ally",
                   number_last4="0101", kind=AccountKind.CHECKING, name="Example")


def _ledger() -> tuple[Account, list[LedgerEntry]]:
    account = _account()
    rows = (
        ("t1", date(2026, 1, 6), Decimal("-88.10"), "KOHLS #1043", TxType.EXPENSE),
        ("t2", date(2026, 2, 1), Decimal("19500.00"),
         "Transfer from x9999 outside estate", TxType.TRANSFER),
    )
    return account, [
        LedgerEntry(account=account,
                    transaction=Transaction(id=row_id, account_id="a1", date=day,
                                            amount=amount, description=text,
                                            source="model"),
                    categorization=Categorization(tx_type=tx_type))
        for row_id, day, amount, text, tx_type in rows]


def _report(entries):
    valuations = (Valuation(id="v1", period_id="p", category="Cash — x0101",
                            beginning=Decimal("0"), ending=Decimal("0")),)
    return compute_report(entries, ReportInputs(valuations=valuations, changes=()))


def _report_with_a_calculated_line():
    """A report that already explains an investment (calculated) and a sale (entered).

    Beginning 7000, ending 6500, one 1000 expense: required changes 500. Vanguard's
    +500 is calculated from Part I; the -300 sale is entered; the residual is 300.
    """
    checking = Account(id="c1", label="Ally Checking", kind=AccountKind.CHECKING,
                       name="Example")
    brokerage = Account(id="b1", label="Vanguard", kind=AccountKind.BROKERAGE,
                        name="Example")
    expense = LedgerEntry(
        account=checking,
        transaction=Transaction(id="t1", account_id="c1", date=date(2026, 1, 6),
                                amount=Decimal("-1000"), description="fee",
                                source="model"),
        categorization=Categorization(tx_type=TxType.EXPENSE))
    valuations = (
        Valuation(id="v1", period_id="p", category="Cash",
                  beginning=Decimal("2000"), ending=Decimal("1000"),
                  account_id="c1"),
        Valuation(id="v2", period_id="p", category="Vanguard",
                  beginning=Decimal("5000"), ending=Decimal("5500"),
                  account_id="b1"),
    )
    return compute_report([expense], ReportInputs(
        valuations=valuations,
        changes=(ChangeLine("Sale", Decimal("-300")),),
        investments=investment_moves([checking, brokerage], valuations)))


# --------------------------------------------------------------------------- #
# the reconciler
# --------------------------------------------------------------------------- #
def test_the_reconciler_turns_a_reply_into_a_proposal() -> None:
    _account_, entries = _ledger()
    model = StubModel({
        "lines": [{"label": "Funds transferred in", "amount": "19500",
                   "rationale": "the transfer row"}],
        "problems": [{"kind": "missing-change", "detail": "no line explains it",
                      "reference": "Transfer from"}],
        "explanation": "one external transfer in"})
    proposal = LlmReconciler(model).propose(_report(entries), entries)
    assert [line.label for line in proposal.lines] == ["Funds transferred in"]
    assert proposal.problems[0].kind == "missing-change"
    assert proposal.provider == "stub@localhost"


def test_the_prompt_carries_aggregates_and_redacted_rows() -> None:
    _account_, entries = _ledger()
    model = StubModel({"lines": [{"label": "x", "amount": "1"}]})
    LlmReconciler(model).propose(_report(entries), entries)
    prompt = model.calls[0][-1]["content"]
    assert "required_changes" in prompt and "ledger_rows" in prompt
    assert "ledger_rows_omitted" in prompt
    assert "KOHLS" in prompt
    # an account number in a description is redacted before it leaves the machine
    assert "x9999" not in prompt


def test_the_prompt_sends_a_consistent_identity_and_the_calculated_lines() -> None:
    """The model must be able to reconcile the figures it is handed.

    ``required_changes - explained_total`` has to equal the ``residual``, and the
    auto-calculated investment lines must be visible — otherwise the model is left
    to invent a line to close the gap (which is what it used to do).
    """
    _, entries = _ledger()
    report = _report_with_a_calculated_line()
    model = StubModel({"lines": [{"label": "x", "amount": "1"}]})
    LlmReconciler(model).propose(report, entries)
    sent = json.loads(model.calls[0][-1]["content"])

    identity = sent["identity"]
    assert (Decimal(identity["required_changes"])
            - Decimal(identity["explained_total"])) == Decimal(identity["residual"])
    assert {line["kind"] for line in sent["part_iv_lines"]} == {"asset", "entered"}
    # each asset's movement is worked out for the model, never left to it
    assert {row["change"] for row in sent["part_i"]} == {"-1000", "500"}


def test_an_asset_with_no_account_is_handed_over_ready_to_propose() -> None:
    """Real estate has no calculated line, so Part IV must carry it by hand."""
    valuations = (Valuation(id="v1", period_id="p", category="Real estate",
                            beginning=Decimal("15000"), ending=Decimal("0")),)
    report = compute_report([], ReportInputs(valuations=valuations))
    model = StubModel({"lines": [{"label": "x", "amount": "1"}]})
    LlmReconciler(model).propose(report, [])
    sent = json.loads(model.calls[0][-1]["content"])
    assert [c["label"] for c in sent["candidate_changes"]] == ["Real estate"]
    assert sent["candidate_changes"][0]["amount"] == "-15000"


def test_a_proposal_counts_the_calculated_lines_as_explained() -> None:
    """The residual the review shows is the report's own residual, not an inflated one."""
    _, entries = _ledger()
    report = _report_with_a_calculated_line()
    model = StubModel({"lines": [{"label": "rest", "amount": str(report.residual)}]})
    proposal = LlmReconciler(model).propose(report, entries)

    # +500 calculated (Vanguard) and -300 entered (sale)
    assert proposal.existing == Decimal("200")
    assert proposal.residual_after([]) == report.residual
    assert proposal.ties()


def test_a_remote_endpoint_is_refused_without_an_opt_in() -> None:
    _account_, entries = _ledger()
    model = StubModel({"lines": [{"label": "x", "amount": "1"}]}, local=False)
    with pytest.raises(ReconciliationUnavailable) as excinfo:
        LlmReconciler(model).propose(_report(entries), entries)
    assert "not on this machine" in str(excinfo.value)


def test_a_model_failure_is_said_not_swallowed() -> None:
    _account_, entries = _ledger()
    model = StubModel(urllib.error.URLError("boom"))
    with pytest.raises(ReconciliationUnavailable) as excinfo:
        LlmReconciler(model).propose(_report(entries), entries)
    assert "could not answer" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# the application surfaces
# --------------------------------------------------------------------------- #
def _seed_case(app) -> str:
    period = app.add_period(case_number="C-1", court="Example County",
                            subject_name="Jordan", filer_name="Alex",
                            start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    held = app.add_account(period.id, "Ally Checking", kind=AccountKind.CHECKING,
                           number_last4="0101")
    app.add_asset_value(period.id, category="B. Cash — Ally x0101",
                        beginning=Decimal("0"), ending=Decimal("0"),
                        account_id=held.id)
    with app.backend.unit_of_work() as uow:
        uow.transactions.add_many([Transaction(
            id=str(uuid.uuid4()), account_id=held.id, date=date(2026, 1, 6),
            amount=Decimal("-88.10"), description="KOHLS #1043", source="model")])
        uow.commit()
    return period.id


def test_propose_reconciliation_writes_nothing(any_store) -> None:
    _provider, settings = any_store
    model = StubModel({"lines": [{"label": "Something", "amount": "0.00"}]})
    with App(settings) as app:
        period_id = _seed_case(app)
        proposal = app.propose_reconciliation(period_id, client=model)
        assert [line.label for line in proposal.lines] == ["Something"]
        with app.backend.unit_of_work() as uow:
            actions = [entry.action for entry in uow.audit.list()]
        assert "reconcile.propose" in actions
        assert app.list_snapshots(period_id) == []            # nothing was filed


def test_apply_reconciliation_records_rows_and_audits(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _seed_case(app)
        app.apply_reconciliation(period_id, [ChangeLine("Sold", Decimal("-15000"))])
        # a second apply merges by label: same label replaces, a new one is added
        app.apply_reconciliation(period_id,
                                 [ChangeLine("Sold", Decimal("-14000")),
                                  ChangeLine("Fees", Decimal("-10"))],
                                 source="stub@localhost")
        changes = app.list_changes(period_id)
        with app.backend.unit_of_work() as uow:
            actions = [entry.action for entry in uow.audit.list()]

    assert [(c.label, c.amount) for c in changes] == \
        [("Fees", Decimal("-10")), ("Sold", Decimal("-14000"))]
    assert all(c.provenance is Provenance.PROVIDER for c in changes)
    assert {c.source for c in changes} == {"stub@localhost"}
    assert actions.count("reconcile.apply") == 2
