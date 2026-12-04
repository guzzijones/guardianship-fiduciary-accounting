Configuration
=============

Almost nothing needs configuring: ``gfa`` runs against a local SQLite file with
the deterministic labeling rules and a local model endpoint. This page is what to
change when you want something else.

Where the settings live
-----------------------

.. list-table::
   :header-rows: 1
   :widths: 24 76

   * - Source
     - Holds
   * - ``config.yaml``
     - The provider chain and the non-secret model settings. Readable, and
       editable by hand or by the app.
   * - ``secrets.env``
     - Your API key. **Your file**: the tool never writes it, and refuses to read
       it unless it is ``0600``.
   * - the environment
     - Anything you would rather export, and the database URL.
   * - ``--env-file FILE``
     - A ``KEY=VALUE`` file to load first, handy for keeping a case's settings
       together.

Both files live under ``$GFA_CONFIG_DIR``, else
``$XDG_CONFIG_HOME/guardianship``, else ``~/.config/guardianship`` (on Windows,
``%APPDATA%\guardianship``).

Values are resolved in this order, highest first:

.. code-block:: text

   command-line flags  >  environment  >  --env-file  >  secrets.env  >  config.yaml  >  defaults

The model endpoint
------------------

.. code-block:: yaml
   :caption: ~/.config/guardianship/config.yaml

   providers:
   - rules
   - llm
   model:
     url: https://ollama.com/v1
     name: deepseek-v4.1-flash
     reasoning_effort: none
     allow_remote: true

.. code-block:: console
   :caption: ~/.config/guardianship/secrets.env — must be chmod 600

   GFA_AI_API_KEY=...

.. list-table::
   :header-rows: 1
   :widths: 22 20 58

   * - Setting
     - Default
     - What it is
   * - ``model.url`` / ``GFA_AI_URL``
     - ``http://localhost:11434/v1``
     - The OpenAI-compatible endpoint. Naming the **URL** is the only thing that
       moves traffic off this machine.
   * - ``model.name`` / ``GFA_AI_MODEL``
     - ``llama3.1``
     - The model to ask.
   * - ``model.timeout`` / ``GFA_AI_TIMEOUT``
     - ``60``
     - Seconds to wait for one call. A reading that exceeds it is split into
       smaller ranges rather than abandoned.
   * - ``model.max_tokens`` / ``GFA_AI_MAX_TOKENS``
     - ``4096``
     - The most a reply may contain. Not a nicety — an endpoint is free to generate
       until it stops, so without a cap a model that does not stop makes the call
       hang until the *timeout* gives up. Generous, because one labeling request
       asks for a batch of labels; a single call may set its own smaller cap.
   * - ``model.reasoning_effort`` / ``GFA_AI_REASONING_EFFORT``
     - *(not sent)*
     - How hard a **reasoning** model may think. A reasoner left to itself can spend
       every token it is given on private reasoning and return nothing at all:
       ``deepseek-v4.1-flash`` filled a 4096-token cap with reasoning and answered
       with empty content. ``none`` makes it answer directly (~5s instead of a
       timeout). Nothing is sent unless you set it, because a strict endpoint may
       reject a field it does not know. See :doc:`troubleshooting`.
   * - ``model.json_mode`` / ``GFA_AI_JSON_MODE``
     - ``true``
     - Send ``response_format: json_object``. Turn it off if an endpoint rejects
       it; the reply parser tolerates a fenced JSON block either way.
   * - ``model.allow_remote`` / ``GFA_AI_ALLOW_REMOTE``
     - ``false``
     - Whether a **statement's contents** may be sent to an endpoint that is not
       on this machine.
   * - ``GFA_AI_API_KEY``
     - *(empty)*
     - The key. Keep it in ``secrets.env``, mode ``0600``.

.. warning::

   ``allow_remote`` is the consent that matters. Reading a statement sends the
   statement, not a redacted shape, so with it off a remote endpoint is refused
   and the app says why. Labeling transactions sends only a redacted description,
   so it is unaffected.

The variable set is ``GFA_AI_*``. ``GFA_LLM_*`` is accepted as an alias for any of
them, for a setup that predates the rename. **Ollama's own ``OLLAMA_*`` names are
not read** — a second spelling with its own defaults is how an endpoint drifts
somewhere unintended.

Where a URL came from is reported by ``gfa``'s startup banner, and the key is
always shown masked.

A local model
-------------

.. code-block:: console

   $ scripts/install_ollama.sh          # rootless, CPU-only
   $ ollama serve & ollama pull llama3.1

That is the default endpoint, so nothing else is needed, and nothing can leave the
machine. ``scripts/mock_llm.py`` is an offline toy endpoint for development:

.. code-block:: console

   $ python scripts/mock_llm.py --port 8123 &
   $ export GFA_AI_URL=http://localhost:8123/v1 GFA_AI_MODEL=mock

Providers
---------

``providers`` is the ordered chain. A row a provider is not confident about
escalates to the next one, and the last provider is the backstop — :doc:`labels`
explains the split, the escalation threshold, and what it means for what leaves your
machine.

.. code-block:: console

   $ export GFA_PROVIDERS=rules,llm

The names come from the ``gfa.categorizers`` entry-point group, so a third-party
provider is discovered the same way the built-ins are.

The store
---------

There is **one** store: a single SQLite file. Nothing to install, no server, and
nothing to choose — the file is named by ``DATABASE_URL``.

.. list-table::
   :header-rows: 1
   :widths: 22 20 58

   * - Setting
     - Default
     - What it is
   * - ``DATABASE_URL``
     - ``sqlite:///guardianship.sqlite3``
     - The store: one SQLite file. A URL of another scheme is **refused**, by name.
   * - ``GFA_ACTOR``
     - ``auto``
     - Who is recorded as having done something, in the audit trail.

An absolute SQLite path needs four slashes — ``sqlite:////home/you/case.sqlite3``.

A URL that is not a ``sqlite:`` one is refused rather than quietly replaced by a
local file, so a mistyped ``DATABASE_URL`` cannot make you think your data went
somewhere it did not::

   only SQLite is supported: 'postgresql://x/y' is not a sqlite: URL. Set
   DATABASE_URL to a file, e.g. sqlite:///guardianship.sqlite3 (an absolute path
   needs four slashes).

There used to be a second, Postgres-backed store, for a "robust, multi-user
deployment" of several staff against one central database. It was never exercised
by the application anyone runs, and splitting the store split its schema story too:
the server store carried a migration history that the store people actually use did
not, so a schema change could not reach an existing file — which surfaced as
``sqlite3.IntegrityError: NOT NULL constraint failed: accounts.owner`` on the next
write. One store means one schema story; an existing file is brought up to date when
it is opened (:doc:`troubleshooting`).

The application
---------------

.. code-block:: console

   $ gfa --period <id>

.. list-table::
   :header-rows: 1
   :widths: 18 82

   * - Option
     - What it does
   * - ``--period ID``
     - Open a particular case instead of the most recent one.
   * - ``--url``, ``--env-file``, ``--actor``
     - As above.

The Part IV changes and the output folder are **per case** and set in the
application (the *Part IV changes* and *Report rendered* steps), so there is no flag
for either: choosing the output folder with **Choose the output folder…** remembers
it with the case.

Extras
------

Install only what you need; they are additive.

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Extra
     - Adds
   * - ``tui``
     - ``textual`` — the application. Without it ``gfa`` cannot open.
   * - ``xlsx``, ``pdf``, ``statements``
     - Spreadsheet and PDF readers (``statements`` is both).
   * - ``render-python``
     - ``python-docx`` + ``odfpy``, to render the ``.docx`` and ``.ods``.
   * - ``api``
     - FastAPI + uvicorn, for the optional HTTP API.
   * - ``docs``
     - Sphinx, to build this documentation.
   * - ``dev``
     - ``pytest`` + ``httpx``.
