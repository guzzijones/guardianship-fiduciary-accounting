"""Tests for configuration resolution (shared by CLI and API)."""
from __future__ import annotations

import os
import tempfile

import pytest

from guardianship_fiduciary_accounting.settings import (DEFAULT_PROVIDERS,
                                                        DEFAULT_SQLITE_URL,
                                                        Settings)

# Everything the resolver reads, so a variable set on the machine running the
# tests cannot leak in.
_CLEARED = (
    "DATABASE_URL", "GFA_ENV_FILE", "GFA_ACTOR", "GFA_ESCALATE_BELOW", "GFA_PROVIDERS", "GFA_AI_URL", "GFA_AI_MODEL",
    "GFA_AI_API_KEY", "GFA_AI_TIMEOUT", "GFA_AI_JSON_MODE", "GFA_LLM_BASE_URL",
    "GFA_LLM_MODEL", "GFA_LLM_API_KEY", "GFA_LLM_TIMEOUT", "GFA_LLM_JSON_MODE",
    "QUOTED")


def _clear(monkeypatch) -> None:
    """Clear the variables, and point the user's config files somewhere empty.

    ``GFA_CONFIG_DIR`` matters as much as the variables: without it a
    ``config.yaml`` on the machine running the tests would leak in.
    """
    for key in _CLEARED:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GFA_CONFIG_DIR", tempfile.mkdtemp(prefix="gfa-config-"))


def test_defaults(monkeypatch) -> None:
    _clear(monkeypatch)
    settings = Settings.from_env()
    # No configuration at all → a local SQLite file, no server.
    assert settings.database_url == DEFAULT_SQLITE_URL
    assert settings.providers == DEFAULT_PROVIDERS
    assert settings.actor == "auto"
    assert settings.escalate_below == 0.8
    assert settings.config_dir                        # where config.yaml would be


def test_explicit_arguments_win(monkeypatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql://from-env")
    settings = Settings.from_env(
        url="postgresql://from-arg", providers=["rules", "ollama"], actor="aaron")
    assert settings.database_url == "postgresql://from-arg"
    assert settings.providers == ("rules", "ollama")
    assert settings.actor == "aaron"


def test_environment_fallbacks(monkeypatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql://from-env")
    monkeypatch.setenv("GFA_ACTOR", "bob")
    monkeypatch.setenv("GFA_ESCALATE_BELOW", "0.5")
    settings = Settings.from_env()
    assert settings.database_url == "postgresql://from-env"
    assert settings.actor == "bob"
    assert settings.escalate_below == 0.5


def test_env_file_is_loaded_and_does_not_clobber(tmp_path, monkeypatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("GFA_ACTOR", "from-env")
    # A name nothing else reads: this test is about the mechanism, and
    # ``load_env_file`` sets into the real environment.
    path = tmp_path / "debug.env"
    path.write_text('# comment\n\nGFA_ACTOR=from-file\nQUOTED="hi there"\n')

    settings = Settings.from_env(env_file=str(path))

    assert settings.actor == "from-env"                 # the environment wins
    assert os.environ["QUOTED"] == "hi there"           # …and the file still set this


def test_env_file_from_environment(tmp_path, monkeypatch) -> None:
    _clear(monkeypatch)
    path = tmp_path / "debug.env"
    path.write_text("GFA_ACTOR=via-variable\n")
    monkeypatch.setenv("GFA_ENV_FILE", str(path))
    assert Settings.from_env().actor == "via-variable"


def test_providers_from_environment(monkeypatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("GFA_PROVIDERS", "rules, ollama ,")
    assert Settings.from_env().providers == ("rules", "ollama")


def test_missing_env_file_raises(tmp_path, monkeypatch) -> None:
    _clear(monkeypatch)
    with pytest.raises(FileNotFoundError):
        Settings.from_env(env_file=str(tmp_path / "nope.env"))
