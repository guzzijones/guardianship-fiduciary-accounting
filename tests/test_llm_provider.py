"""Tests for the LLM categorization provider (no network — fakes only)."""
from __future__ import annotations

import json
import urllib.request
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.categorize import (LlmCategorizationProvider,
                                                          TxContext,
                                                          build_llm_provider)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      IncomeClass,
                                                      Provenance, TxType)
from guardianship_fiduciary_accounting.llm import (ModelClient, extract_json,
                                                   model_from_env)
from guardianship_fiduciary_accounting.userconfig import (DEFAULT_MAX_TOKENS,
                                                          ModelEndpoint)


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls: list = []

    def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
        self.calls.append(messages)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _ctx(desc: str, amount: str = "-10.00", kind: str = "checking") -> TxContext:
    return TxContext(description=desc, amount=Decimal(amount), account_kind=kind)


def _provider(response, **kw) -> LlmCategorizationProvider:
    return LlmCategorizationProvider(FakeClient(response), **kw)


def test_labels_map_to_categorizations() -> None:
    provider = _provider({"labels": [
        {"index": 0, "type": "expense", "income_class": None, "payee": "Kohl's",
         "transfer_expense": False, "confidence": 0.9, "unknown": False,
         "rationale": "retail merchant"},
    ]})
    (result,) = provider.propose_many([_ctx("KOHLS #1043")])
    assert result.tx_type is TxType.EXPENSE
    assert result.payee == "Kohl's"
    assert result.provenance is Provenance.PROVIDER
    assert result.confidence == 0.9


def test_cross_bank_transfer_is_labelled_transfer() -> None:
    provider = _provider({"labels": [
        {"index": 0, "type": "transfer", "counterparty": "Jane Doe",
         "confidence": 0.6, "rationale": "looks like a person-to-person transfer"},
    ]})
    (result,) = provider.propose_many([_ctx("ZELLE TO JANE DOE", "-500.00")])
    assert result.tx_type is TxType.TRANSFER
    assert result.payee == "Jane Doe"


def test_unknown_flag_yields_none_and_zero_confidence() -> None:
    provider = _provider({"labels": [
        {"index": 0, "unknown": True, "rationale": "cannot identify counterparty"},
    ]})
    (result,) = provider.propose_many([_ctx("MYSTERY TXN")])
    assert result.tx_type is TxType.NONE
    assert result.confidence == 0.0
    assert "unknown" in (result.rationale or "")


def test_missing_label_is_safe() -> None:
    (result,) = _provider({"labels": []}).propose_many([_ctx("X")])
    assert result.tx_type is TxType.NONE and result.confidence == 0.0


def test_call_failure_is_contained() -> None:
    (result,) = _provider(OSError("connection refused")).propose_many([_ctx("X")])
    assert result.tx_type is TxType.NONE
    assert "llm call failed" in (result.rationale or "")


def test_roster_and_income_classes_are_in_the_prompt() -> None:
    client = FakeClient({"labels": []})
    provider = LlmCategorizationProvider(client)
    provider.set_accounts([
        Account(id="1", label="AJ Savings", institution="Ally Bank",
                number_last4="0505", kind=AccountKind.SAVINGS,
                name="Example")])
    provider.propose_many([_ctx("Internet transfer")])
    system = client.calls[0][0]["content"]
    assert "Ally Bank x0505 (savings)" in system
    assert "NOT in the list above is money leaving the estate" in system


def test_batching_splits_calls() -> None:
    client = FakeClient({"labels": []})
    provider = LlmCategorizationProvider(client, batch_size=2)
    provider.propose_many([_ctx("a"), _ctx("b"), _ctx("c")])
    assert len(client.calls) == 2      # 2 + 1


def test_extract_json_handles_code_fences() -> None:
    assert extract_json('```json\n{"labels": []}\n```') == {"labels": []}


class _FakeHTTP:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self._payload).encode()


def test_openai_client_builds_request_and_parses(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode())
        captured["auth"] = request.headers.get("Authorization")
        return _FakeHTTP({"choices": [{"message": {"content": '{"labels": []}'}}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = ModelClient("http://host:11434/v1/", "llama3.1", "secret")
    assert client.chat_json([{"role": "user", "content": "hi"}]) == {"labels": []}
    assert captured["url"] == "http://host:11434/v1/chat/completions"
    assert captured["body"]["model"] == "llama3.1"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["auth"] == "Bearer secret"
    # a cap goes out with every request: a reply that never ends must not hang the
    # call until the socket gives up
    assert captured["body"]["max_tokens"] == DEFAULT_MAX_TOKENS


def test_a_single_call_may_lower_the_token_cap(monkeypatch) -> None:
    """A reconciliation's reply is small; a batch of labels is not. One cap cannot
    suit both, so a call may set its own."""
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode())
        return _FakeHTTP({"choices": [{"message": {"content": "{}"}}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = ModelClient("http://host:11434/v1/", "llama3.1", max_tokens=4096)
    client.chat_json([{"role": "user", "content": "hi"}], max_tokens=128)
    assert captured["body"]["max_tokens"] == 128
    client.chat_json([{"role": "user", "content": "hi"}])
    assert captured["body"]["max_tokens"] == 4096


def test_reasoning_effort_goes_out_only_when_it_is_set(monkeypatch) -> None:
    """A reasoning model must be told to stop thinking, or it never answers — but a
    model that does not reason should not be sent a field it may reject."""
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode())
        return _FakeHTTP({"choices": [{"message": {"content": "{}"}}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    plain = ModelClient("http://host:11434/v1/", "llama3.1")
    plain.chat_json([{"role": "user", "content": "hi"}])
    assert "reasoning_effort" not in captured["body"]

    reasoning = ModelClient("http://host:11434/v1/", "deepseek", reasoning_effort="none")
    reasoning.chat_json([{"role": "user", "content": "hi"}])
    assert captured["body"]["reasoning_effort"] == "none"


def test_the_client_knows_which_endpoints_are_on_this_machine(monkeypatch) -> None:
    """The format builder's local-only guard depends on this."""
    monkeypatch.setenv("GFA_CONFIG_DIR", "/nonexistent")
    monkeypatch.setenv("GFA_AI_URL", "http://127.0.0.1:11434/v1")
    local = model_from_env()
    assert local.is_local is True
    assert local.endpoint == "llama3.1@127.0.0.1"

    monkeypatch.setenv("GFA_AI_URL", "https://api.example.com/v1")
    assert model_from_env().is_local is False


def test_the_client_takes_the_endpoint_it_is_given(monkeypatch) -> None:
    monkeypatch.setenv("GFA_AI_URL", "https://elsewhere.example/v1")
    client = model_from_env(ModelEndpoint(url="http://localhost:1/v1", model="m",
                                          timeout=3.0, json_mode=False))
    assert client.base_url == "http://localhost:1/v1"
    assert client.model == "m" and client.timeout == 3.0 and client.json_mode is False


def test_build_llm_provider_reads_env(monkeypatch) -> None:
    monkeypatch.setenv("GFA_CONFIG_DIR", "/nonexistent")
    monkeypatch.setenv("GFA_AI_URL", "http://example/v1")
    monkeypatch.setenv("GFA_AI_MODEL", "some-model")
    provider = build_llm_provider()
    assert isinstance(provider, LlmCategorizationProvider)
    assert provider.name == "llm"
