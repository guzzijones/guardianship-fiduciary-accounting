Glossary
========

.. glossary::

   Annual Fiduciary Report
      The court filing: every asset, every dollar of income and disbursement,
      reconciled end to end. The engine computes it in Parts I–V plus a Summary.

   account
      A financial account the report covers. Every one you register is the ward's.
      You register it once under a **label** you choose, then read its statements
      against that label.

   account label
      The name you give an account — it *is* the account's identity, unique **within
      the case**. Everything else about an account (institution, last four digits,
      kind, product name) is optional: every account you register is the ward's, so
      the registry itself is the case's estate.

   ward
      The person whose estate is being accounted for.

   fiduciary
      The person responsible for the estate — the guardian/conservator who files
      the report.

   period
      The reporting window (a start and end date) plus the case identity. Reports
      and verifications are filed against a period.

   transaction
      One statement row: a date, an amount, a description, and the account it
      belongs to.

   record
      A statement row as the **Records** step shows it: the transaction, the
      account it is in, and the label its shape has been given. The Records step
      changes the *row* — its date, amount, description or account — not the
      label, because a label is keyed to a shape and the labeling step is where
      that is decided.

   label
      The engine's decision about a transaction: its ``type``, an ``income_class``
      for income, and whether it is a ``transfer_expense``. The screen's word for
      what the store calls a **decision**; both mean the classification written down
      against a **shape**. Labels are live — there is no approval gate — and editing
      one edits every row of its shape. See :doc:`labels`.

   type
      ``income``, ``expense``, ``transfer`` (a movement between the estate's own
      accounts, excluded from income and disbursements), or ``none`` (internal
      activity, e.g. a reinvestment).

   income class
      The sub-type of an income row: ``check``, ``interest``, ``pension``,
      ``refund``, ``reimbursement``, ``social security``, ``dividend``,
      ``capital gain``, ``flp``, or ``other``.

   transfer expense
      A transfer *out* to a destination the registry does not claim — money leaving
      the estate. It counts as a disbursement and is detailed on the "tx to aj"
      sheet.

   shape
      The key a label is filed under, computed from three things: the account's
      **kind**, the **sign** of the amount, and the normalised description with
      **digits kept**. One label therefore covers every row of that shape, and a
      row whose description, amount sign or account kind changes *becomes a
      different shape* and needs labeling again. The key itself is called a
      *fingerprint* in the code and shown in the Labels table. See :doc:`labels`.

   provider
      A source of proposed labels. The core ships ``rules`` (deterministic,
      offline) and ``llm`` (any OpenAI-compatible endpoint); others are **plugins**
      discovered through the ``gfa.categorizers`` entry point. Which run, and in
      what order, is the ``providers`` setting.

   secrets file
      ``secrets.env`` in your configuration directory — the API key, mode ``0600``,
      written by you and never by this tool. A file other users could read is
      refused rather than used.

   escalation
      Running providers in order: a non-final provider's label is accepted only
      when it is confident enough, and uncertain rows are handed to the next
      provider.

   snapshot
      The immutable record of a filed report: the figures plus a content digest. A
      filed year stays reproducible even if the rules change.

   checklist
      The case as the application shows it: one line per step, with a mark for
      each one's state, and the step that is next. The rules behind it — what is
      done, what is blocked, and what depends on what — are data, computed from
      the case rather than hard-coded in the screen.

   reading
      Getting transactions out of a statement. There is no format: a table (CSV,
      XLSX) is read by the engine, once a model has said *which column is which*;
      prose (a PDF's text) has no table, so the model supplies the rows. Either way
      the reading is a **proposal** until it passes the gate.

   mapping
      The one thing a model decides for a table: which column is the date, which is
      the amount, which carries the payee, and where the transactions start and
      end. Everything after that is the engine reading the file itself.

   undo
      Reversing one statement read: **Undo the last import** removes exactly the
      rows that read added, found by the ``import_id`` the read stamps on each row.
      It only reverses the most recent read. Labels are keyed to shapes rather than
      rows, so re-reading the statement lands on the review you already did.

   the gate
      The checks a reading must pass before a row reaches the ledger: every line
      accounted for, every amount parsed as an exact decimal by the engine, every
      data line read under the mapping, and the statement's own closing balance
      reconciled. A failure is handed back to the model as a correction, a bounded
      number of times, and then refused. See :doc:`statements`.

   residual
      The small, visible Part IV line that absorbs statement-date and rounding
      differences. It must stay within ``$100``; a larger one means something is
      unexplained. Because the Part IV total is *defined* to make the Summary tie,
      the residual is the figure that actually says whether the report reconciles.

   calculated change
      A Part IV line the engine works out rather than one you enter: an
      **investment** account's Part I movement, ``ending − beginning`` — a market
      going up or down. Cash accounts get none, because their movement is already
      income and disbursements. An entered line that names an account replaces
      that account's calculated line. See :doc:`workflow`.

   beginning value
      An asset's Part I figure at the **start** of the period — normally last
      year's ending, off the prior report or the opening statement. Nothing carries
      it forward: a new case starts blank, and a balance read off a statement
      arrives with the beginning left at ``0`` for you to correct.

   verification
      The independent recompute that checks a filed report: ``difference == 0``,
      the residual within tolerance, and every transaction labeled.
