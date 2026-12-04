#!/usr/bin/env python3
"""A tiny OpenAI-compatible mock model server, for offline development.

It lets you exercise both model paths end to end with no API key: start it, point
``GFA_AI_URL`` at it, then

    gfa format build my_bank_csv statement.csv --save   # it proposes a spec
    gfa categorize --provider rules --provider llm      # it labels the tail

It answers ``POST /v1/chat/completions`` with a deterministic toy "model": labels by
keyword, and derives a statement spec from the column shapes it is given.

    python scripts/mock_llm.py --port 8123
    export GFA_AI_URL=http://localhost:8123/v1
    export GFA_AI_MODEL=mock
"""
from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer

# The port the docs suggest pointing GFA_AI_URL at.
DEFAULT_PORT = 8123
# The phrase in the builder's system prompt that says "this is a format request".
_SPEC_REQUEST = "statement format specs"


def _label(description: str, amount: float, kind: str) -> dict:
    d = description.upper()
    if "ZELLE" in d or "PERSON TO PERSON" in d or "P2P" in d:
        return {"type": "transfer", "counterparty": description.title(),
                "confidence": 0.6,
                "rationale": "person-to-person payment; possibly another estate account"}
    if "KOHLS" in d:
        return {"type": "expense", "payee": "Kohl's", "confidence": 0.95,
                "rationale": "retail merchant"}
    if "BLACKBEAR" in d:
        return {"type": "expense", "payee": "BlackBear Sports TV", "confidence": 0.9,
                "rationale": "subscription merchant"}
    if "REINVESTMENT" in d or "SWEEP" in d:
        return {"type": "none", "confidence": 1.0, "rationale": "internal activity"}
    return {"type": "none", "unknown": True, "confidence": 0.0,
            "rationale": "could not identify this transaction"}


def _first_json(text: str) -> dict:
    """The first JSON object in a message (the sample sits among prose)."""
    start = text.find("{")
    if start == -1:
        return {}
    try:
        found, _end = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return {}
    return found if isinstance(found, dict) else {}


def _spec_from_sample(payload: dict) -> dict:
    """A toy spec: date column by shape, amount by shape, payee by name."""
    columns = [c for c in payload.get("columns", []) if isinstance(c, dict)]

    def first(kind):
        return next((c for c in columns if c.get("kind") == kind), None)

    date, amount = first("date"), first("money") or first("number")
    description = first("text")
    if date is None or amount is None:
        return {}                       # let the engine's checks reject it
    spec = {
        "delimiter": payload.get("delimiter", ","),
        "header_row": payload.get("header_row", 1),
        "date": {"column": date["name"],
                 "formats": [date.get("example_shape") or "%Y-%m-%d"]},
        "amount": {"column": amount["name"]},
        "identity": [date["name"], amount["name"]],
        "required": [date["name"]],
    }
    if description is not None:
        spec["description"] = {"columns": [description["name"]]}
        spec["identity"].append(description["name"])
    return spec


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        messages = body.get("messages", [])
        system = next((m["content"] for m in messages if m.get("role") == "system"), "")
        user = next((m["content"] for m in reversed(messages)
                     if m.get("role") == "user"), "")

        if _SPEC_REQUEST in system:
            content = json.dumps(_spec_from_sample(_first_json(user)))
        else:
            try:
                transactions = json.loads(user)
            except json.JSONDecodeError:
                transactions = []
            labels = []
            for tx in transactions:
                label = _label(tx.get("description", ""), float(tx.get("amount", 0)),
                               tx.get("account_kind", ""))
                label["index"] = tx.get("index")
                label.setdefault("income_class", None)
                label.setdefault("payee", None)
                label.setdefault("purpose", None)
                label.setdefault("transfer_expense", False)
                label.setdefault("unknown", False)
                labels.append(label)
            content = json.dumps({"labels": labels})

        payload = {"choices": [{"message": {"content": content}}]}
        encoded = json.dumps(payload).encode()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *args) -> None:  # keep the console quiet
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    print("mock LLM listening on http://localhost:%d/v1" % args.port)
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
