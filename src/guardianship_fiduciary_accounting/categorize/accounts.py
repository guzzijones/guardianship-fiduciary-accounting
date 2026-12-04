"""Account-number helpers used when resolving counterparties of transfers."""
from __future__ import annotations

import re

# statements render account numbers as a masked run, e.g. XXXXXX0505.
_ACCOUNT_TOKEN = re.compile(r"(?i)\bX{4,}(\d{3,})\b")


def extract_last4(description: str, *, digits: int = 4) -> str | None:
    """Return the trailing digits of the first masked account number, if any."""
    match = _ACCOUNT_TOKEN.search(description)
    if match is None:
        return None
    value = match.group(1)
    return value[-digits:]
