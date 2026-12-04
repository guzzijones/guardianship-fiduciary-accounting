API reference
=============

The engine's public **Python** surface: the `App` use cases a script (or the HTTP
API, or the terminal application) calls, the domain model those calls speak, the
providers a deployment can plug in, and the computation, rendering and
verification the whole thing is built around.

Everything on these pages is generated from the source with Sphinx `autodoc`, so
it matches the code by construction. If you are **preparing a report**, you want
:doc:`/library` and the user guide, not this reference; come here when you are
writing a script against the library, a new categorization provider, or a render
backend.

.. note::

   **What is public.** A module's public names are the ones it exports in
   ``__all__``; for modules that do not declare one, the names listed on these
   pages are the public surface. Everything else — the private helpers, the ORM
   rows, the widgets' internals — is an implementation detail and may change
   without notice. :class:`~guardianship_fiduciary_accounting.app.App` and the
   value types it takes and returns are the stable entry point.

How to read a page
------------------

* **The application layer** (:doc:`app`) is where behaviour lives — the screen and
  the HTTP adapter are thin wrappers over it, so nothing here is duplicated.
* **The domain** (:doc:`domain`) is provider-agnostic plain data; it imports no
  SQLAlchemy and no framework.
* **A seam** (:doc:`repositories`, :doc:`store`) is where a provider plugs in. The
  Protocols are the contract; SQLite is the one implementation.
* **The engine** (:doc:`categorize`, :doc:`ingest`, :doc:`compute`,
  :doc:`render`, :doc:`verify`, :doc:`workflow`) is the pipeline, each stage
  independent and separately testable.

.. toctree::
   :maxdepth: 1
   :caption: API reference

   app
   config
   domain
   repositories
   store
   categorize
   llm
   ingest
   compute
   render
   verify
   workflow
   http
   tui
