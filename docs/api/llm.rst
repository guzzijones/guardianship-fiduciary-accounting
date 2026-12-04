The model client
================

One place knows how to talk to a model: any OpenAI-compatible
``/chat/completions`` endpoint, over a plain ``urllib`` POST — no third-party
dependency. *Where* the endpoint is, which key it wants, and which spelling of
each setting wins are decided in :mod:`guardianship_fiduciary_accounting.userconfig`
(see :doc:`config`); this module only speaks HTTP.

The client is shared by the ``llm`` categorization provider and the statement
reader, so there is one timeout policy, one retry story and one JSON extraction.

.. automodule:: guardianship_fiduciary_accounting.llm.client
   :members:
   :undoc-members:
   :show-inheritance:
