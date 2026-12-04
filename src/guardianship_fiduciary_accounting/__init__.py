"""Annual fiduciary / guardianship accounting engine.

Public entry points live under the sub-packages::

    domain/        provider-agnostic dataclasses (Account, Transaction, ...)
    repositories/  Protocol interfaces every storage provider implements
    providers/     concrete storage providers (postgres, ...)
    categorize/    categorization provider plugin API + helpers
    ingest/        statement source adapters
    compute/       Annual Fiduciary Report computation
    render/        workbook / document render backends
    verify/        independent recomputation gate
"""
from __future__ import annotations

__version__ = "0.1.0"

from . import domain

__all__ = ["domain", "__version__"]
