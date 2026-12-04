The domain model
================

The types the library API speaks — provider-agnostic plain dataclasses and closed
vocabularies. Nothing here imports SQLAlchemy, a web framework, or a storage
driver: a provider maps these onto its own rows, and the engine computes over
them.

The two vocabularies that carry the report's meaning are
:class:`~guardianship_fiduciary_accounting.domain.TxType` (what a row *is* for the
report) and :class:`~guardianship_fiduciary_accounting.domain.Provenance` (who
decided it — the determinism boundary). Money is a
:class:`~decimal.Decimal` everywhere, never a float.

.. automodule:: guardianship_fiduciary_accounting.domain
   :members:
   :undoc-members:
   :show-inheritance:
