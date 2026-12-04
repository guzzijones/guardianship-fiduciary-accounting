Categorization
==============

Assigning a transaction its ``type``, ``income_class`` and
``transfer_expense`` — the labels the report is computed from. A provider only
**proposes**; a persisted decision (keyed by a stable fingerprint) is the system of
record, so your edits survive a re-run and an LLM can never poison the arithmetic.

Providers are consulted **only** on a fingerprint cache-miss, and only with a
redacted :class:`~guardianship_fiduciary_accounting.categorize.TxContext` unless
the caller opts out. Core ships ``rules`` (deterministic, offline) and ``llm``
(any OpenAI-compatible endpoint); another provider is a **plugin**, discovered
through the ``gfa.categorizers`` entry point, and nothing is special-cased.

The provider plugin API
-----------------------

.. automodule:: guardianship_fiduciary_accounting.categorize.provider
   :members: CategorizationProvider, BatchCategorizationProvider, TxContext
   :undoc-members:

Fingerprints — the shape a label is keyed to
--------------------------------------------

.. automodule:: guardianship_fiduciary_accounting.categorize.fingerprint
   :members:
   :undoc-members:

The deterministic rules provider
--------------------------------

.. automodule:: guardianship_fiduciary_accounting.categorize.rules
   :members:
   :undoc-members:

Provider discovery
------------------

.. automodule:: guardianship_fiduciary_accounting.categorize.registry
   :members:
   :undoc-members:

The service
-----------

.. automodule:: guardianship_fiduciary_accounting.categorize.service
   :members:
   :undoc-members:

The ``llm`` provider
--------------------

.. automodule:: guardianship_fiduciary_accounting.categorize.llm
   :members:
   :undoc-members:

Account-number helpers
----------------------

.. automodule:: guardianship_fiduciary_accounting.categorize.accounts
   :members:
   :undoc-members:
