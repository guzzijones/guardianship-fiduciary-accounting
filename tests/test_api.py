"""Tests for the HTTP API adapter (no behaviour of its own — it calls App).

Every route is scoped to a case (D30), so the seed makes a period and each call
passes its id.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.domain import (Account, AccountKind, Period,
                                                      Transaction)
from guardianship_fiduciary_accounting.settings import Settings

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient                       # noqa: E402

from guardianship_fiduciary_accounting.api import create_app    # noqa: E402


def _seed(provider) -> str:
    period = Period(id=str(uuid.uuid4()), case_number="C-1", court="Example County",
                    subject_name="Jordan", filer_name="Alex",
                    start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    checking = Account(id=str(uuid.uuid4()), label="Ally Checking",
                       institution="Ally Bank", number_last4="0101",
                       kind=AccountKind.CHECKING, name="Example", period_id=period.id)
    transaction = Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                              date=date(2026, 1, 6), amount=Decimal("-88.10"),
                              description="KOHLS #1043", source="statement")
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.accounts.add(checking)
        uow.transactions.add_many([transaction])
        uow.commit()
    return period.id


@pytest.fixture
def client(database_url):
    app = App(Settings(database_url=database_url, providers=("rules",)))
    try:
        yield TestClient(create_app(app))
    finally:
        app.close()


def test_meta_exposes_vocabulary(client) -> None:
    meta = client.get("/meta").json()
    assert "income" in meta["types"]
    assert "social security" in meta["income_classes"]
    assert "rules" in meta["providers"]


def test_categorize_then_list_then_edit(provider, client) -> None:
    pid = _seed(provider)

    summary = client.post("/categorize", params={"period": pid}).json()
    assert summary["labeled"] == 1

    labels = client.get("/labels", params={"period": pid}).json()
    assert len(labels) == 1
    reference = labels[0]["fingerprint"]
    assert labels[0]["categorization"]["type"] == "expense"
    assert labels[0]["categorization"]["provenance"] == "rule"
    assert labels[0]["total_amount"] == -88.10

    detail = client.get(f"/labels/{reference}", params={"period": pid}).json()
    assert detail["fingerprint"] == reference
    assert detail["edited_at"] is None

    edited = client.patch(f"/labels/{reference}", params={"period": pid},
                          json={"payee": "Kohl's"})
    assert edited.status_code == 200
    body = edited.json()
    assert body["categorization"]["payee"] == "Kohl's"
    assert body["categorization"]["provenance"] == "human"
    assert body["edited_by"] == "auto"
    assert body["edited_at"] is not None


def test_filters_and_limit(provider, client) -> None:
    pid = _seed(provider)
    client.post("/categorize", params={"period": pid})
    assert len(client.get("/labels", params={"period": pid,
                                             "max_confidence": 0.6}).json()) == 1
    assert client.get("/labels", params={"period": pid, "type": "income"}).json() == []
    assert len(client.get("/labels", params={"period": pid, "limit": 1}).json()) == 1
    assert client.get("/labels", params={"period": pid,
                                         "search": "kohls"}).json() != []


def test_errors(provider, client) -> None:
    pid = _seed(provider)
    client.post("/categorize", params={"period": pid})
    assert client.get("/labels/nope", params={"period": pid}).status_code == 404
    assert client.patch("/labels/nope", params={"period": pid},
                        json={"payee": "x"}).status_code == 404
    reference = client.get("/labels", params={"period": pid}).json()[0]["fingerprint"]
    assert client.patch(f"/labels/{reference}", params={"period": pid},
                        json={}).status_code == 400


def test_counts(provider, client) -> None:
    pid = _seed(provider)
    client.post("/categorize", params={"period": pid})
    counts = client.get("/counts", params={"period": pid}).json()
    assert counts == {"labels": 1, "low_confidence": 1, "edited": 0}


def test_openapi_schema_is_available(client) -> None:
    schema = client.get("/openapi.json").json()
    assert "/labels" in schema["paths"]
    assert "LabelOut" in schema["components"]["schemas"]
