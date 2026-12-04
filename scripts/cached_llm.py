"""A reply cache for development: ask the model once, then iterate for free.

Reading a 572-row statement through a hosted model takes minutes, and tuning the
prompt means reading it again and again. This wraps a
:class:`~guardianship_fiduciary_accounting.llm.ModelClient` and keeps every reply
on disk under a key derived from the request, so a repeat of the same request is
instant and the network is only touched for something new.

Development only — nothing in the engine imports it. Run the trial with:

    .venv/bin/python scripts/try_extract.py <file> "<account label>" --cache /tmp/opencode/replies
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Sequence


class CachedClient:
    """A ``ModelClient`` that remembers its replies, keyed by the request."""

    def __init__(self, inner: Any, directory: str | Path) -> None:
        self.inner = inner
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    # -- the client's surface (what the caller relies on) -------------------
    @property
    def endpoint(self) -> str:
        return self.inner.endpoint

    @property
    def is_local(self) -> bool:
        return self.inner.is_local

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def base_url(self) -> str:
        return self.inner.base_url

    def chat_json(self, messages: Sequence[dict[str, str]], *,
                  temperature: float = 0.0) -> dict[str, Any]:
        key = self._key(messages, temperature)
        path = self.directory / ("%s.json" % key)
        if path.is_file():
            self.hits += 1
            return json.loads(path.read_text(encoding="utf-8"))
        self.misses += 1
        reply = self.inner.chat_json(messages, temperature=temperature)
        path.write_text(json.dumps(reply, indent=1, ensure_ascii=False),
                        encoding="utf-8")
        return reply

    def _key(self, messages: Sequence[dict[str, str]], temperature: float) -> str:
        basis = json.dumps(
            {"model": self.model, "temperature": temperature,
             "messages": list(messages)},
            sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:32]

    def summary(self) -> str:
        return "%d from cache, %d asked" % (self.hits, self.misses)
