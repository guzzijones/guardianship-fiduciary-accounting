"""The one model client: any OpenAI-compatible ``/chat/completions`` endpoint.

Shared by the ``llm`` categorization provider and the statement-format builder, so
there is a single place that knows how to talk to a model. *Where* the endpoint is,
which key it wants and which spelling of each setting wins are decided in
:mod:`..userconfig`; this module only speaks HTTP.

No third-party dependency: the request is a plain ``urllib`` POST.
"""
from __future__ import annotations

import json
import urllib.request
from typing import Any, Sequence

from ..userconfig import (DEFAULT_JSON_MODE, DEFAULT_MAX_TOKENS,
                          DEFAULT_REASONING_EFFORT, DEFAULT_TIMEOUT,
                          ModelEndpoint, endpoint_host, is_local_endpoint,
                          resolve_endpoint)


def extract_json(content: str) -> dict[str, Any]:
    """The JSON object in a model reply, tolerating a Markdown code fence around it."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        newline = text.find("\n")
        if newline != -1:
            text = text[newline + 1:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in model response")
    return json.loads(text[start:end + 1])


class ModelClient:
    """Minimal client for an OpenAI-compatible ``/chat/completions`` endpoint."""

    def __init__(self, base_url: str, model: str, api_key: str = "",
                 *, timeout: float = DEFAULT_TIMEOUT,
                 max_tokens: int = DEFAULT_MAX_TOKENS,
                 reasoning_effort: str | None = DEFAULT_REASONING_EFFORT,
                 json_mode: bool = DEFAULT_JSON_MODE) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        self.json_mode = json_mode

    @property
    def endpoint(self) -> str:
        """``model@host`` — how the endpoint is named in messages and logs."""
        return "%s@%s" % (self.model, endpoint_host(self.base_url) or self.base_url)

    @property
    def is_local(self) -> bool:
        """True when the endpoint is on this machine, so nothing can leave it.

        The format builder refuses a remote endpoint without an explicit opt-in,
        so this has to survive every refactor of this class.
        """
        return is_local_endpoint(self.base_url)

    def chat_json(self, messages: Sequence[dict[str, str]],
                  *, temperature: float = 0.0,
                  max_tokens: int | None = None) -> dict[str, Any]:
        """One call, parsed as a JSON object. Raises on a transport or parse error.

        ``max_tokens`` overrides this client's cap for the one call — a small
        request (a reconciliation) should not be allowed to ramble for as long as a
        large one (a batch of labels) may.
        """
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "temperature": temperature,
        }
        cap = self.max_tokens if max_tokens is None else max_tokens
        if cap:
            payload["max_tokens"] = cap
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if self.json_mode:
            payload["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer %s" % (self.api_key or "none"),
            },
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            content = json.dumps(content)
        return extract_json(content)


def model_from_env(endpoint: ModelEndpoint | None = None) -> ModelClient:
    """A client for the endpoint the user's configuration asks for."""
    resolved = endpoint if endpoint is not None else resolve_endpoint()
    return ModelClient(resolved.url, resolved.model, resolved.api_key,
                       timeout=resolved.timeout, max_tokens=resolved.max_tokens,
                       reasoning_effort=resolved.reasoning_effort,
                       json_mode=resolved.json_mode)
