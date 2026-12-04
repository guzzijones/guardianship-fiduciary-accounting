"""Discovery of categorization providers.

Every provider is a **plugin**: the ``gfa.categorizers`` entry-point group is the one
source, and each entry point resolves to a zero-argument callable returning a
:class:`CategorizationProvider`. The engine declares ``rules`` (deterministic,
offline) and ``llm`` (any OpenAI-compatible endpoint) as entry points of its own, so
a plain install is usable — but nothing is special-cased, and a provider from another
distribution is a first-class citizen.

Which of them run, and in what order, comes from ``--provider``, else
``$GFA_PROVIDERS``, else the user's ``config.yaml`` (see :mod:`..userconfig`).
"""
from __future__ import annotations

import importlib.metadata
from typing import Callable, Mapping, Sequence

from ..userconfig import DEFAULT_PROVIDERS
from .provider import CategorizationProvider

ENTRY_POINT_GROUP = "gfa.categorizers"

ProviderFactory = Callable[[], CategorizationProvider]

# Names kept working after the two model providers were collapsed into one.
PROVIDER_ALIASES = {"ollama": "llm"}


def _entry_points() -> dict[str, ProviderFactory]:
    """Every provider the installed distributions advertise."""
    found: dict[str, ProviderFactory] = {}
    entries = importlib.metadata.entry_points()
    if hasattr(entries, "select"):
        selected = entries.select(group=ENTRY_POINT_GROUP)
    else:  # Python 3.10 mapping interface
        selected = entries.get(ENTRY_POINT_GROUP, [])  # type: ignore[attr-defined]
    for entry in selected:
        found[entry.name] = entry.load()
    return found


def available_providers() -> Mapping[str, ProviderFactory]:
    """Every provider that can be run, including the kept-alive alias names."""
    found = dict(_entry_points())
    for alias, target in PROVIDER_ALIASES.items():
        if target in found and alias not in found:
            found[alias] = found[target]
    return found


def load_providers(names: Sequence[str] | None = None) -> list[CategorizationProvider]:
    """Instantiate the named providers, in order (default: the shipped chain)."""
    available = available_providers()
    if not available:
        raise KeyError(
            "no categorization providers are installed: a plain install should "
            "provide `rules` and `llm`, so this env is probably missing the "
            "package's entry points. See `gfa provider list`.")
    chosen = list(names) if names else list(DEFAULT_PROVIDERS)
    instances: list[CategorizationProvider] = []
    for name in chosen:
        factory = available.get(name)
        if factory is None:
            raise KeyError("unknown categorization provider %r (available: %s)"
                           % (name, ", ".join(sorted(available))))
        instances.append(factory())
    return instances
