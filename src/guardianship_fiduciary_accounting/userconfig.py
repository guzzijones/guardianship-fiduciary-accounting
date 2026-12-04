"""The user's own configuration: which providers, and where the model lives.

Two files, with different jobs and different trust:

``config.yaml``
    Readable and hand-editable, written by ``gfa provider use``: the ordered
    **provider chain**, and the *non-secret* settings every model plugin shares
    (URL, model name, timeout, token cap, JSON mode).

``secrets.env``
    Created by **you**, never written by us, mode ``0600``, holding the API key and
    little else. A key another local user could read is worth stopping for, so a file
    that is not ``0600`` is refused rather than quietly used.

Both are found under ``$GFA_CONFIG_DIR``, else ``$XDG_CONFIG_HOME/guardianship`` on
POSIX (``%APPDATA%\\guardianship`` on Windows).

Values are resolved in one order, highest first::

    CLI flags > the environment > --env-file > secrets.env > config.yaml > defaults

The uniform variable set is ``GFA_AI_*``. ``GFA_LLM_*`` is accepted as an alias, so a
setup that predates this needs no change.
"""
from __future__ import annotations

import os
import stat
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

# Where the user's files live, and what they are called.
ENV_CONFIG_DIR = "GFA_CONFIG_DIR"
APP_DIRNAME = "guardianship"
CONFIG_FILENAME = "config.yaml"
SECRETS_FILENAME = "secrets.env"
# A secrets file must be readable by its owner alone.
SECRETS_MODE = 0o600

# The uniform variable set. These are canonical; the other spellings are aliases
# kept so nothing that already worked has to change.
CANONICAL = {
    "url": "GFA_AI_URL",
    "model": "GFA_AI_MODEL",
    "api_key": "GFA_AI_API_KEY",
    "timeout": "GFA_AI_TIMEOUT",
    "max_tokens": "GFA_AI_MAX_TOKENS",
    "reasoning_effort": "GFA_AI_REASONING_EFFORT",
    "json_mode": "GFA_AI_JSON_MODE",
    "allow_remote": "GFA_AI_ALLOW_REMOTE",
}
ALIASES = {
    "url": ("GFA_LLM_BASE_URL",),
    "model": ("GFA_LLM_MODEL",),
    "api_key": ("GFA_LLM_API_KEY",),
    "timeout": ("GFA_LLM_TIMEOUT",),
    "max_tokens": ("GFA_LLM_MAX_TOKENS",),
    "reasoning_effort": ("GFA_LLM_REASONING_EFFORT",),
    "json_mode": ("GFA_LLM_JSON_MODE",),
    "allow_remote": (),
}

DEFAULT_URL = "http://localhost:11434/v1"
DEFAULT_MODEL = "llama3.1"
# Seconds to wait for one model call.
DEFAULT_TIMEOUT = 60.0
# The most a reply may contain. A cap is not a nicety: an OpenAI-compatible
# endpoint is free to generate until it stops, and a model that does not stop
# makes the call hang until the *socket* gives up (observed: a reconcile call
# with no cap ran past 100s and timed out; the same call with a cap answered in
# ~9s). Generous, because one categorizer request asks for up to a batch of 40
# labels, but still bounded.
DEFAULT_MAX_TOKENS = 4096
# How hard a **reasoning** model is allowed to think, sent only when the
# configuration asks for it. A reasoner left to itself can spend every token it is
# given on its private reasoning and never emit an answer at all — observed with
# ``deepseek-v4.1-flash``, which filled a 4096-token cap with reasoning and
# returned empty content, three times running. ``none`` makes it answer directly
# (~5s rather than a timeout). Models that do not reason ignore it; a strict
# endpoint that rejects unknown fields is why it is opt-in rather than always sent.
DEFAULT_REASONING_EFFORT: str | None = None
DEFAULT_JSON_MODE = True
# The chain used when nothing says otherwise: the categorizer that ships with the
# engine, which is deterministic and offline.
DEFAULT_PROVIDERS = ("rules",)

# Hosts that mean "this machine", so nothing leaves it.
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})

_CONFIG_KEYS = frozenset({"providers", "model"})
_MODEL_KEYS = frozenset({"url", "name", "timeout", "max_tokens", "reasoning_effort",
                         "json_mode", "allow_remote"})
_TRUTHY = ("1", "true", "True", "yes", "on")


# --------------------------------------------------------------------------- #
# where the files are
# --------------------------------------------------------------------------- #
def default_config_dir() -> Path:
    """``$GFA_CONFIG_DIR``, else the platform's place for a user's configuration."""
    override = os.environ.get(ENV_CONFIG_DIR)
    if override:
        return Path(override).expanduser()
    if os.name == "nt":                                  # pragma: no cover
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_DIRNAME
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / APP_DIRNAME


def config_path(directory: str | Path | None = None) -> Path:
    return _directory(directory) / CONFIG_FILENAME


def secrets_path(directory: str | Path | None = None) -> Path:
    return _directory(directory) / SECRETS_FILENAME


def _directory(directory: str | Path | None) -> Path:
    if directory is None:
        return default_config_dir()
    return Path(directory).expanduser()


# --------------------------------------------------------------------------- #
# config.yaml — readable, non-secret
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ModelSettings:
    """The non-secret model settings, as ``config.yaml`` holds them.

    ``None`` means "the file does not say", so the value falls through to the
    environment and then to a default.
    """

    url: str | None = None
    # The model's name, e.g. ``llama3.1``.
    name: str | None = None
    timeout: float | None = None
    # The most the model may reply with; ``None`` means "the file does not say".
    max_tokens: int | None = None
    # How hard a reasoning model may think; ``None`` means "the file does not say",
    # and nothing is sent.
    reasoning_effort: str | None = None
    json_mode: bool | None = None
    # Whether a statement may be sent to an endpoint that is not on this machine.
    # Off unless the user has said so in the application (D20).
    allow_remote: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in (
            ("url", self.url), ("name", self.name), ("timeout", self.timeout),
            ("max_tokens", self.max_tokens),
            ("reasoning_effort", self.reasoning_effort),
            ("json_mode", self.json_mode),
            ("allow_remote", self.allow_remote)) if value is not None}


@dataclass(frozen=True)
class UserConfig:
    """What lives in ``config.yaml``: the provider chain and the endpoint."""

    providers: tuple[str, ...] = DEFAULT_PROVIDERS
    model: ModelSettings = field(default_factory=ModelSettings)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"providers": list(self.providers)}
        model = self.model.to_dict()
        if model:
            data["model"] = model
        return data

    def to_yaml(self) -> str:
        header = ("# The providers that label transactions, in order: a row a provider\n"
                  "# is not confident about escalates to the next one.\n"
                  "# Non-secret settings only — the API key belongs in %s,\n"
                  "# which this tool never writes.\n"
                  % SECRETS_FILENAME)
        return header + yaml.safe_dump(self.to_dict(), sort_keys=False,
                                       allow_unicode=True)


def load_config(directory: str | Path | None = None) -> UserConfig:
    """Read ``config.yaml`` (a missing file means "all defaults")."""
    path = config_path(directory)
    if not path.is_file():
        return UserConfig()
    with open(path, encoding="utf-8") as handle:
        try:
            data: Any = yaml.safe_load(handle)
        except yaml.YAMLError as exc:
            raise ValueError("%s is not valid YAML: %s" % (path, exc)) from exc
    if data is None:
        return UserConfig()
    if not isinstance(data, dict):
        raise ValueError("%s must hold a mapping" % path)
    unknown = sorted(set(data) - _CONFIG_KEYS)
    if unknown:
        raise ValueError("%s has unknown key(s) %s (allowed: %s)"
                         % (path, ", ".join(repr(key) for key in unknown),
                            ", ".join(sorted(_CONFIG_KEYS))))
    return UserConfig(providers=_providers(data.get("providers"), path),
                      model=_model(data.get("model"), path))


def save_config(config: UserConfig, directory: str | Path | None = None) -> Path:
    """Write ``config.yaml``, creating the directory if it is not there yet."""
    path = config_path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config.to_yaml(), encoding="utf-8")
    return path


def _providers(value: Any, path: Path) -> tuple[str, ...]:
    if value is None:
        return DEFAULT_PROVIDERS
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",")]
    if not isinstance(value, (list, tuple)):
        raise ValueError("%s: providers must be a list of names" % path)
    names = tuple(str(item).strip() for item in value if str(item).strip())
    return names or DEFAULT_PROVIDERS


def _model(value: Any, path: Path) -> ModelSettings:
    if value is None:
        return ModelSettings()
    if not isinstance(value, dict):
        raise ValueError("%s: model must be a mapping" % path)
    unknown = sorted(set(value) - _MODEL_KEYS)
    if unknown:
        raise ValueError("%s: model has unknown key(s) %s (allowed: %s)"
                         % (path, ", ".join(repr(key) for key in unknown),
                            ", ".join(sorted(_MODEL_KEYS))))
    timeout = value.get("timeout")
    if timeout is not None:
        try:
            timeout = float(timeout)
        except (TypeError, ValueError) as exc:
            raise ValueError("%s: model.timeout %r is not a number"
                             % (path, timeout)) from exc
    return ModelSettings(url=_text(value, "url"), name=_text(value, "name"),
                         timeout=timeout, max_tokens=_count(value, "max_tokens"),
                         reasoning_effort=_text(value, "reasoning_effort"),
                         json_mode=_flag(value, "json_mode"),
                         allow_remote=_flag(value, "allow_remote"))


def _count(value: Mapping[str, Any], key: str) -> int | None:
    """A positive whole number from the file, or ``None`` when it does not say."""
    raw = value.get(key)
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError("model.%s must be a whole number of tokens" % key)
    if raw <= 0:
        raise ValueError("model.%s must be greater than zero" % key)
    return raw


def _text(value: Mapping[str, Any], key: str) -> str | None:
    raw = value.get(key)
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("model.%s must be a non-empty string" % key)
    return raw.strip()


def _flag(value: Mapping[str, Any], key: str) -> bool | None:
    raw = value.get(key)
    if raw is None:
        return None
    if not isinstance(raw, bool):
        raise ValueError("model.%s must be true or false" % key)
    return raw


# --------------------------------------------------------------------------- #
# secrets.env — yours, mode 0600, never written here
# --------------------------------------------------------------------------- #
def read_secrets(directory: str | Path | None = None) -> dict[str, str]:
    """The variables in ``secrets.env``, refusing a file others could read."""
    path = secrets_path(directory)
    if not path.is_file():
        return {}
    require_private(path)
    return parse_env_file(path)


def require_private(path: Path) -> None:
    """Fail, with the fix, when a secrets file is group- or world-readable."""
    if os.name != "posix":                              # pragma: no cover
        return                      # mode bits mean little on Windows
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ValueError(
            "%s is readable by other users (mode %04o).\n"
            "  fix it with:  chmod %o %s" % (path, mode, SECRETS_MODE, path))


def parse_env_file(path: Path) -> dict[str, str]:
    """``KEY=VALUE`` lines into a mapping (blank lines and ``#`` are ignored)."""
    values: dict[str, str] = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key:
                values[key] = value.strip().strip('"').strip("'")
    return values


# --------------------------------------------------------------------------- #
# the resolved endpoint
# --------------------------------------------------------------------------- #
def endpoint_host(url: str) -> str:
    """The host of an endpoint, lower-cased, for messages and the local check."""
    return (urllib.parse.urlparse(url).hostname or "").lower()


def is_local_endpoint(url: str) -> bool:
    """True when the endpoint is on this machine, so nothing can leave it."""
    return endpoint_host(url) in LOCAL_HOSTS


@dataclass(frozen=True)
class ModelEndpoint:
    """The model endpoint the user's configuration asks for."""

    url: str = DEFAULT_URL
    model: str = DEFAULT_MODEL
    api_key: str = ""
    timeout: float = DEFAULT_TIMEOUT
    # The most a reply may contain — see :data:`DEFAULT_MAX_TOKENS` for why.
    max_tokens: int = DEFAULT_MAX_TOKENS
    # How hard a reasoning model may think, or ``None`` to send nothing — see
    # :data:`DEFAULT_REASONING_EFFORT` for why this is opt-in.
    reasoning_effort: str | None = DEFAULT_REASONING_EFFORT
    json_mode: bool = DEFAULT_JSON_MODE
    # Whether a statement's contents may be sent to an endpoint off this machine.
    allow_remote: bool = False
    # Which setting named the URL — so a message can say where it came from.
    source: str = "default"

    @property
    def name(self) -> str:
        """``model@host`` — how the endpoint is named in messages."""
        return "%s@%s" % (self.model, endpoint_host(self.url) or self.url)

    @property
    def is_local(self) -> bool:
        return is_local_endpoint(self.url)

    @property
    def masked_key(self) -> str:
        """The key, with only its last four characters showing."""
        if not self.api_key:
            return "(none)"
        tail = self.api_key[-4:]
        return "%s%s" % ("*" * min(8, len(self.api_key) - len(tail)), tail)


def resolve_endpoint(directory: str | Path | None = None,
                     environ: Mapping[str, str] | None = None,
                     overrides: Mapping[str, Any] | None = None) -> ModelEndpoint:
    """Resolve the model endpoint from the files, the environment and the defaults."""
    config = load_config(directory)
    secrets = read_secrets(directory)
    # The real environment wins over the secrets file; both win over config.yaml.
    env = dict(secrets)
    env.update(os.environ if environ is None else environ)
    chosen = dict(overrides or {})

    url, source = _pick(env, "url")
    if url is None:
        url, source = (config.model.url, "config") if config.model.url else (None, None)
    url = as_base_url(url) if url is not None else DEFAULT_URL

    timeout, _ = _pick(env, "timeout")
    if timeout is None and config.model.timeout is not None:
        timeout = str(config.model.timeout)
    try:
        seconds = float(timeout) if timeout is not None else DEFAULT_TIMEOUT
    except ValueError as exc:
        raise ValueError("the model timeout %r is not a number" % timeout) from exc

    model, _ = _pick(env, "model")
    api_key, _ = _pick(env, "api_key")
    max_tokens, _ = _pick(env, "max_tokens")
    reasoning_effort, _ = _pick(env, "reasoning_effort")
    json_mode, _ = _pick(env, "json_mode")
    allow_remote, _ = _pick(env, "allow_remote")

    cap = max_tokens
    if cap is None and config.model.max_tokens is not None:
        cap = str(config.model.max_tokens)
    try:
        tokens = int(cap) if cap is not None else DEFAULT_MAX_TOKENS
    except ValueError as exc:
        raise ValueError("the model token cap %r is not a whole number" % cap) from exc
    if tokens <= 0:
        raise ValueError("the model token cap %r must be greater than zero" % cap)

    return ModelEndpoint(
        url=url.rstrip("/") or DEFAULT_URL,
        model=chosen.get("model") or model or config.model.name or DEFAULT_MODEL,
        api_key=chosen.get("api_key") or api_key or "",
        timeout=seconds,
        max_tokens=tokens,
        reasoning_effort=(reasoning_effort if reasoning_effort is not None
                          else config.model.reasoning_effort),
        json_mode=(_as_bool(json_mode) if json_mode is not None
                   else (config.model.json_mode if config.model.json_mode is not None
                         else DEFAULT_JSON_MODE)),
        allow_remote=(_as_bool(allow_remote) if allow_remote is not None
                      else bool(config.model.allow_remote)),
        source=source or "default")


def _pick(env: Mapping[str, str], key: str) -> tuple[str | None, str | None]:
    """The first spelling of a setting that is set, and which one it was."""
    for name in (CANONICAL[key],) + ALIASES[key]:
        value = env.get(name)
        if value:
            return value.strip(), name
    return None, None


def _as_bool(value: str) -> bool:
    return value.strip() in _TRUTHY


def as_base_url(value: str) -> str:
    """A base URL from whatever was typed — ``localhost:11434`` is a common one.

    A missing scheme and a missing path are filled in, because an
    OpenAI-compatible endpoint lives at ``/v1``. A value that already has a path
    (``…/v1``, or a gateway at ``…/llm``) is left alone.
    """
    text = value.strip().rstrip("/")
    if not text.startswith(("http://", "https://")):
        text = "http://" + text
    if not urllib.parse.urlparse(text).path.strip("/"):
        text = text.rstrip("/") + "/v1"
    return text


def providers_from(env: Mapping[str, str] | None = None,
                   names: Sequence[str] | None = None,
                   directory: str | Path | None = None) -> tuple[str, ...]:
    """The provider chain: explicit names, else ``$GFA_PROVIDERS``, else the file."""
    if names:
        return tuple(names)
    raw = (env.get("GFA_PROVIDERS") if env is not None
           else os.environ.get("GFA_PROVIDERS"))
    if raw:
        listed = tuple(part.strip() for part in raw.split(",") if part.strip())
        if listed:
            return listed
    return load_config(directory).providers
