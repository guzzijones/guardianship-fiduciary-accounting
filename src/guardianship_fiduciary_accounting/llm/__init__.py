"""The model client, shared by categorization and statement-format building.

The endpoint, the key and the resolution rules live in :mod:`..userconfig`.
"""
from __future__ import annotations

from .client import ModelClient, extract_json, model_from_env

__all__ = ["ModelClient", "model_from_env", "extract_json"]
