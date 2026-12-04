"""Every schema change the SQLite store has had, in order.

A fresh file runs all of them; a file written before the history existed is
**stamped** at the revision that matches its shape (see ``runner.adopt``) and then
runs the rest. That is why ``0001`` describes the shape *as it was* — with the two
columns that later revisions remove — rather than the shape as it is now.
"""
from __future__ import annotations

from .runner import adopt, config, current, downgrade, revision, upgrade

__all__ = ["adopt", "config", "current", "downgrade", "revision", "upgrade"]
