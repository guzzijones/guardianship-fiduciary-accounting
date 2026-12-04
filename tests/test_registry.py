"""Tests for categorization provider discovery."""
from __future__ import annotations

import pytest

from guardianship_fiduciary_accounting.categorize.registry import (available_providers,
                                                                   load_providers)
from guardianship_fiduciary_accounting.categorize.rules import RulesProvider


def test_rules_is_always_available() -> None:
    assert "rules" in available_providers()


def test_load_default_provider_is_rules() -> None:
    providers = load_providers()
    assert len(providers) == 1
    assert isinstance(providers[0], RulesProvider)
    assert providers[0].name == "rules"


def test_unknown_provider_raises() -> None:
    with pytest.raises(KeyError):
        load_providers(["does-not-exist"])
