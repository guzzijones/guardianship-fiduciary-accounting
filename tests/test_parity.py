"""Parity: the HTTP adapter and the app layer must not drift.

The guard against "adapter logic repeated in a UI". Everything the API does is the
app layer doing it, so an edit made through the API is visible through the app
layer, and vice versa. (There used to be a CLI half to this; the CLI is gone — D19
— and the terminal application drives these same use cases, so the argument is the
one that still has a second surface to drift from.)
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App, LabelEdit, LabelFilter
from guardianship_fiduciary_accounting.domain import (Account, AccountKind, Period,
                                                      Transaction)
from guardianship_fiduciary_accounting.settings import Settings

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient                        # noqa: E402

from guardianship_fiduciary_accounting.api import create_app      # noqa: E402


def _seed_one(provider) -> str:
    """A case with one labeled shape; returns the period id (D30: per case)."""
    period = Period(id=str(uuid.uuid4()), case_number="C-1", court="Example County",
                    subject_name="Jordan", filer_name="Alex",
                    start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    checking = Account(id=str(uuid.uuid4()), label="Ally Checking",
                       institution="Ally Bank", number_last4="0101",
                       kind=AccountKind.CHECKING, name="Example", period_id=period.id)
    transaction = Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                              date=date(2026, 1, 6), amount=Decimal("-88.10"),
                              description="KOHLS #1043", source="model")
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.accounts.add(checking)
        uow.transactions.add_many([transaction])
        uow.commit()
    return period.id


def _settings(database_url) -> Settings:
    return Settings(database_url=database_url, providers=("rules",))


def test_edit_via_api_is_visible_via_app(provider, database_url) -> None:
    pid = _seed_one(provider)
    settings = _settings(database_url)
    with App(settings) as app:
        app.categorize(pid, actor="tester")
        reference = app.list_labels(pid)[0].fingerprint

    with App(settings) as app, TestClient(create_app(app)) as client:
        response = client.patch("/labels/%s" % reference,
                                params={"period": pid},
                                json={"payee": "Kohl's", "type": "expense"})
        assert response.status_code == 200

    with App(settings) as app:
        decision = app.get_label(pid, reference)
    assert decision is not None
    assert decision.categorization.payee == "Kohl's"


def test_edit_via_app_is_visible_via_api(provider, database_url) -> None:
    pid = _seed_one(provider)
    settings = _settings(database_url)
    with App(settings) as app:
        app.categorize(pid, actor="tester")
        reference = app.list_labels(pid)[0].fingerprint
        app.edit_label(pid, reference, LabelEdit(payee="Kohl's", type="expense"),
                       actor="tester")

    with App(settings) as app, TestClient(create_app(app)) as client:
        body = client.get("/labels/%s" % reference,
                          params={"period": pid}).json()
    assert body["categorization"]["payee"] == "Kohl's"


def test_api_and_app_agree_on_filters(provider, database_url) -> None:
    pid = _seed_one(provider)
    settings = _settings(database_url)
    with App(settings) as app:
        app.categorize(pid, actor="tester")
        through_app = {item.fingerprint for item in app.list_labels(
            pid, LabelFilter(tx_type="expense"))}

        by_shape = {item.fingerprint for item in app.list_labels(pid, LabelFilter(
            account_kind="checking", min_rows=1, sort="most-rows"))}

    with App(settings) as app, TestClient(create_app(app)) as client:
        body = client.get("/labels",
                          params={"period": pid, "type": "expense"}).json()
        assert {item["fingerprint"] for item in body} == through_app

        # the shape filters are the app's filters: same rows, and the kind comes back
        shaped = client.get("/labels", params={"period": pid,
                                               "account_kind": "checking",
                                               "min_rows": 1,
                                               "sort": "most-rows"}).json()
        assert {item["fingerprint"] for item in shaped} == by_shape
        assert {item["account_kind"] for item in shaped} == {"checking"}

        # and an order the engine does not know is refused, not ignored
        refused = client.get("/labels",
                             params={"period": pid, "sort": "by-vibes"})
        assert refused.status_code == 422
        assert "by-vibes" in refused.json()["detail"]
