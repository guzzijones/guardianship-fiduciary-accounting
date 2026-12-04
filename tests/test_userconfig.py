"""The user's own configuration: the provider chain, and the model endpoint.

Two files with different trust — a readable ``config.yaml``, and a ``secrets.env``
that has to be ``0600`` — and one resolution order, highest first:

    CLI flags > the environment > --env-file > secrets.env > config.yaml > defaults
"""
from __future__ import annotations

import os

import pytest

from guardianship_fiduciary_accounting import userconfig

pytestmark = pytest.mark.skipif(os.name != "posix",
                                reason="file modes are a POSIX idea")


def _write(directory, name: str, text: str, *, mode: int | None = None):
    path = directory / name
    path.write_text(text, encoding="utf-8")
    if mode is not None:
        path.chmod(mode)
    return path


# --------------------------------------------------------------------------- #
# what the endpoint resolves to
# --------------------------------------------------------------------------- #
def test_the_defaults_are_a_local_ollama(tmp_path) -> None:
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={})
    assert endpoint.url == userconfig.DEFAULT_URL == "http://localhost:11434/v1"
    assert endpoint.model == userconfig.DEFAULT_MODEL
    assert endpoint.api_key == ""
    assert endpoint.timeout == userconfig.DEFAULT_TIMEOUT
    assert endpoint.max_tokens == userconfig.DEFAULT_MAX_TOKENS
    assert endpoint.json_mode is True
    assert endpoint.is_local and endpoint.source == "default"


def test_the_uniform_names_are_read(tmp_path) -> None:
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_AI_URL": "https://api.openai.com/v1", "GFA_AI_MODEL": "gpt-4o-mini",
        "GFA_AI_API_KEY": "sk-secret", "GFA_AI_TIMEOUT": "5",
        "GFA_AI_MAX_TOKENS": "512", "GFA_AI_JSON_MODE": "0"})
    assert endpoint.url == "https://api.openai.com/v1"
    assert endpoint.model == "gpt-4o-mini"
    assert endpoint.api_key == "sk-secret"
    assert endpoint.timeout == 5.0
    assert endpoint.max_tokens == 512
    assert endpoint.json_mode is False
    assert not endpoint.is_local
    assert endpoint.source == "GFA_AI_URL"


def test_the_token_cap_comes_from_the_file_and_must_be_a_number(tmp_path) -> None:
    """A cap is what stops a reply that never ends from hanging the call, so it is
    read like any other setting — and a nonsense one is refused, not ignored."""
    _write(tmp_path, userconfig.CONFIG_FILENAME, "model:\n  max_tokens: 2048\n")
    assert userconfig.resolve_endpoint(tmp_path, environ={}).max_tokens == 2048

    _write(tmp_path, userconfig.CONFIG_FILENAME, "model:\n  max_tokens: lots\n")
    with pytest.raises(ValueError) as excinfo:
        userconfig.resolve_endpoint(tmp_path, environ={})
    assert "max_tokens" in str(excinfo.value)


def test_reasoning_effort_is_off_unless_asked_for(tmp_path) -> None:
    """A reasoning model left to itself can spend every token thinking and never
    answer, so the setting exists — but nothing is sent unless it is set, because a
    strict endpoint may reject a field it does not know."""
    assert userconfig.resolve_endpoint(tmp_path, environ={}).reasoning_effort is None

    _write(tmp_path, userconfig.CONFIG_FILENAME,
           "model:\n  reasoning_effort: none\n")
    assert userconfig.resolve_endpoint(
        tmp_path, environ={}).reasoning_effort == "none"

    from_env = userconfig.resolve_endpoint(
        tmp_path, environ={"GFA_AI_REASONING_EFFORT": "low"})
    assert from_env.reasoning_effort == "low"               # the environment wins


def test_the_earlier_spellings_still_work(tmp_path) -> None:
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_LLM_BASE_URL": "https://gw.example/v1", "GFA_LLM_MODEL": "m",
        "GFA_LLM_API_KEY": "k"})
    assert endpoint.url == "https://gw.example/v1"
    assert endpoint.model == "m" and endpoint.api_key == "k"
    assert endpoint.source == "GFA_LLM_BASE_URL"


def test_a_bare_host_is_given_a_scheme_and_the_openai_path(tmp_path) -> None:
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_AI_URL": "127.0.0.1:11434", "GFA_AI_MODEL": "llama3.2:1b"})
    assert endpoint.url == "http://127.0.0.1:11434/v1"
    assert endpoint.model == "llama3.2:1b"
    assert endpoint.is_local

    with_scheme = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_AI_URL": "https://box.local:11434/"})
    assert with_scheme.url == "https://box.local:11434/v1"

    with_path = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_AI_URL": "https://gw.example/llm"})
    assert with_path.url == "https://gw.example/llm"       # already has a path


def test_a_key_alone_does_not_move_the_endpoint_off_this_machine(tmp_path) -> None:
    """Naming the endpoint is how you leave the machine — not a stray key."""
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_AI_API_KEY": "secret"})
    assert endpoint.api_key == "secret"
    assert endpoint.url == userconfig.DEFAULT_URL and endpoint.is_local


def test_the_uniform_name_beats_the_alias(tmp_path) -> None:
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_AI_MODEL": "canonical", "GFA_LLM_MODEL": "legacy"})
    assert endpoint.model == "canonical"
    assert endpoint.source == "default"          # the *url* still came from nowhere


def test_ollamas_own_variable_names_are_not_read(tmp_path) -> None:
    """They were a second spelling of settings that already had one, so they went."""
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={
        "OLLAMA_HOST": "http://box:1", "OLLAMA_MODEL": "m",
        "OLLAMA_API_KEY": "k", "OLLAMA_TIMEOUT": "5"})
    assert endpoint.url == userconfig.DEFAULT_URL
    assert endpoint.model == userconfig.DEFAULT_MODEL
    assert endpoint.api_key == ""
    assert endpoint.timeout == userconfig.DEFAULT_TIMEOUT


def test_the_environment_beats_the_secrets_file(tmp_path) -> None:
    _write(tmp_path, userconfig.SECRETS_FILENAME, "GFA_AI_API_KEY=from-file\n",
           mode=userconfig.SECRETS_MODE)
    from_file = userconfig.resolve_endpoint(tmp_path, environ={})
    assert from_file.api_key == "from-file"

    from_env = userconfig.resolve_endpoint(tmp_path, environ={
        "GFA_AI_API_KEY": "from-env"})
    assert from_env.api_key == "from-env"


def test_the_config_file_is_used_when_the_environment_is_quiet(tmp_path) -> None:
    userconfig.save_config(userconfig.UserConfig(model=userconfig.ModelSettings(
        url="http://box:1234/v1", name="local-model", timeout=7, json_mode=False)),
        tmp_path)
    endpoint = userconfig.resolve_endpoint(tmp_path, environ={})
    assert endpoint.url == "http://box:1234/v1"
    assert endpoint.model == "local-model"
    assert endpoint.timeout == 7.0 and endpoint.json_mode is False
    assert endpoint.source == "config"

    overridden = userconfig.resolve_endpoint(tmp_path,
                                             environ={"GFA_AI_MODEL": "env-model"})
    assert overridden.model == "env-model"       # the environment still wins


# --------------------------------------------------------------------------- #
# secrets.env
# --------------------------------------------------------------------------- #
def test_a_missing_secrets_file_is_simply_empty(tmp_path) -> None:
    assert userconfig.read_secrets(tmp_path) == {}


def test_a_secrets_file_others_could_read_is_refused(tmp_path) -> None:
    path = _write(tmp_path, userconfig.SECRETS_FILENAME, "GFA_AI_API_KEY=k\n",
                  mode=0o644)
    with pytest.raises(ValueError) as excinfo:
        userconfig.read_secrets(tmp_path)
    message = str(excinfo.value)
    assert "readable by other users" in message
    assert "chmod 600" in message and str(path) in message


def test_a_group_readable_secrets_file_is_refused_too(tmp_path) -> None:
    _write(tmp_path, userconfig.SECRETS_FILENAME, "GFA_AI_API_KEY=k\n", mode=0o640)
    with pytest.raises(ValueError):
        userconfig.read_secrets(tmp_path)


def test_a_private_secrets_file_is_read(tmp_path) -> None:
    _write(tmp_path, userconfig.SECRETS_FILENAME,
           "# my key\n\nGFA_AI_API_KEY='sk-abc'\nnot a setting\n",
           mode=userconfig.SECRETS_MODE)
    assert userconfig.read_secrets(tmp_path) == {"GFA_AI_API_KEY": "sk-abc"}


def test_the_key_is_masked_for_display() -> None:
    assert userconfig.ModelEndpoint().masked_key == "(none)"
    masked = userconfig.ModelEndpoint(api_key="sk-1234567890").masked_key
    assert masked.endswith("7890") and set(masked[:-4]) == {"*"}


# --------------------------------------------------------------------------- #
# config.yaml
# --------------------------------------------------------------------------- #
def test_a_config_round_trips_and_mentions_the_secrets_file(tmp_path) -> None:
    config = userconfig.UserConfig(
        providers=("rules", "llm"),
        model=userconfig.ModelSettings(url="http://box:1/v1", name="m"))
    path = userconfig.save_config(config, tmp_path)
    assert path == tmp_path / userconfig.CONFIG_FILENAME
    assert userconfig.load_config(tmp_path) == config
    assert userconfig.SECRETS_FILENAME in path.read_text()   # points at the key file


def test_a_missing_config_means_the_defaults(tmp_path) -> None:
    assert userconfig.load_config(tmp_path) == userconfig.UserConfig()
    assert userconfig.load_config(tmp_path).providers == ("rules",)


def test_a_config_is_validated(tmp_path) -> None:
    _write(tmp_path, userconfig.CONFIG_FILENAME, "providers: [rules]\nnope: 1\n")
    with pytest.raises(ValueError) as excinfo:
        userconfig.load_config(tmp_path)
    assert "unknown key" in str(excinfo.value)

    _write(tmp_path, userconfig.CONFIG_FILENAME, "model:\n  nope: 1\n")
    with pytest.raises(ValueError) as excinfo:
        userconfig.load_config(tmp_path)
    assert "model has unknown key" in str(excinfo.value)

    _write(tmp_path, userconfig.CONFIG_FILENAME, "model:\n  timeout: lots\n")
    with pytest.raises(ValueError) as excinfo:
        userconfig.load_config(tmp_path)
    assert "not a number" in str(excinfo.value)

    _write(tmp_path, userconfig.CONFIG_FILENAME, "providers: 7\n")
    with pytest.raises(ValueError) as excinfo:
        userconfig.load_config(tmp_path)
    assert "must be a list" in str(excinfo.value)


def test_broken_yaml_names_the_file(tmp_path) -> None:
    path = _write(tmp_path, userconfig.CONFIG_FILENAME, "providers: [rules\n")
    with pytest.raises(ValueError) as excinfo:
        userconfig.load_config(tmp_path)
    assert str(path) in str(excinfo.value)


def test_providers_come_from_names_then_the_environment_then_the_file(tmp_path) -> None:
    userconfig.save_config(userconfig.UserConfig(providers=("llm",)), tmp_path)
    assert userconfig.providers_from(directory=tmp_path) == ("llm",)
    assert userconfig.providers_from(env={"GFA_PROVIDERS": "rules, llm ,"},
                                     directory=tmp_path) == ("rules", "llm")
    assert userconfig.providers_from(names=["llm", "rules"], env={},
                                     directory=tmp_path) == ("llm", "rules")
    assert userconfig.providers_from(env={}, directory=tmp_path) == ("llm",)


def test_config_dir_can_be_pointed_anywhere(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(userconfig.ENV_CONFIG_DIR, str(tmp_path / "elsewhere"))
    assert userconfig.default_config_dir() == tmp_path / "elsewhere"
    assert userconfig.config_path().parent == tmp_path / "elsewhere"
