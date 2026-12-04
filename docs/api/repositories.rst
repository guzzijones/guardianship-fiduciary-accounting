The repository seam
===================

The contract every storage provider implements, in **domain terms**. A provider
maps these Protocols onto its own ORM or driver; portability is guaranteed by the
conformance suite (a CRUD/fingerprint/snapshot-immutability contract every provider
passes), not by a shared schema.

A :class:`~guardianship_fiduciary_accounting.repositories.UnitOfWork` groups the
repositories for one transaction. The caller opens it, does the work, and calls
:meth:`~guardianship_fiduciary_accounting.repositories.UnitOfWork.commit`
explicitly; if an exception escapes the ``with`` block the transaction is rolled
back, so a half-applied import never reaches the file.

.. automodule:: guardianship_fiduciary_accounting.repositories
   :members:
   :undoc-members:
   :show-inheritance:
