"""Configuration, shared by every adapter.

The CLI and the HTTP API both resolve their configuration into one
:class:`Settings` object, so defaults (which providers, what actor, the database
URL, escalation threshold) are decided in exactly one place.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Sequence

from . import userconfig

DEFAULT_PROVIDERS: tuple[str, ...] = userconfig.DEFAULT_PROVIDERS
# The zero-configuration store: a local SQLite file, no server. The desktop app
# lives on SQLite; PostgreSQL is the optional, robust, multi-user store.
DEFAULT_SQLITE_URL = "sqlite:///guardianship.sqlite3"
# Accept a non-final provider's label only at/above this confidence; below it the
# row escalates to the next provider (see CategorizationService._label).
DEFAULT_ESCALATE_BELOW = 0.8
# Labels below this are surfaced to the user as worth a look.
LOW_CONFIDENCE = 0.8


def load_env_file(path: str) -> None:
    """Load ``KEY=VALUE`` lines into the environment (existing values win)."""
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    database_url: str | None = None
    providers: tuple[str, ...] = DEFAULT_PROVIDERS
    actor: str = "auto"
    escalate_below: float = DEFAULT_ESCALATE_BELOW
    # Where the user's own configuration lives (``config.yaml``, ``secrets.env``).
    config_dir: str | None = None

    @classmethod
    def from_env(
        cls,
        *,
        url: str | None = None,
        providers: Sequence[str] | None = None,
        actor: str | None = None,
        escalate_below: float | None = None,
        config_dir: str | None = None,
        env_file: str | None = None,
    ) -> "Settings":
        """Resolve settings from explicit arguments, falling back to the env.

        ``env_file`` (or ``$GFA_ENV_FILE``) is loaded first; values already set
        in the environment are left alone.
        """
        path = env_file or os.environ.get("GFA_ENV_FILE")
        if path:
            if not os.path.exists(path):
                raise FileNotFoundError(path)
            load_env_file(path)

        threshold = escalate_below
        if threshold is None:
            threshold = float(os.environ.get("GFA_ESCALATE_BELOW",
                                             DEFAULT_ESCALATE_BELOW))

        resolved_config_dir = (config_dir or os.environ.get(userconfig.ENV_CONFIG_DIR)
                               or str(userconfig.default_config_dir()))
        resolved_url = url or os.environ.get("DATABASE_URL") or None
        if resolved_url is None:
            resolved_url = DEFAULT_SQLITE_URL
        return cls(
            database_url=resolved_url,
            # The chain comes from --provider, else $GFA_PROVIDERS, else the user's
            # config.yaml, else the deterministic default.
            providers=userconfig.providers_from(names=providers,
                                                directory=resolved_config_dir),
            actor=actor or os.environ.get("GFA_ACTOR", "auto"),
            escalate_below=threshold,
            config_dir=resolved_config_dir,
        )
