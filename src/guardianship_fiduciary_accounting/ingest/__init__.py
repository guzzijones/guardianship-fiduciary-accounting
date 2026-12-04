"""Reading a statement — by the engine, with the model's help where it is needed.

There is **no statement format** here any more (D20): no spec, no `ally_csv`, no
`GFA_FORMAT_DIR`. A statement file is turned into numbered text
(:mod:`.text`), a model answers the one question the engine cannot answer for
itself, and the engine reads the rows (:mod:`.extract`). The reading is then held
to a gate (:mod:`.extract_check`) before anything it says reaches the ledger.

The work splits by what each side is good at:

* a **table** (CSV, XLSX) — the model names the columns, the engine reads every
  row itself: one small request, exact amounts, and a wrong column shows up
  immediately as lines that will not parse;
* **prose** (a PDF's text) — there is no table, so the model supplies the rows, in
  chunks.

``Fingerprinter`` (:mod:`.identity`) is how a row keeps its identity, so reading
the same statement twice adds nothing.
"""
from __future__ import annotations

from .extract import (DEFAULT_ATTEMPTS, DEFAULT_CHUNK_LINES, ExtractedRow,
                      ExtractionProposal, ExtractionRefused, MappingExtractor,
                      RemoteEndpointRefused, SkippedLine, StatementExtractor,
                      TableReading, parse_amount, parse_date, read_statement_with,
                      read_table_rows, read_with_retries, table_reading)
from .extract_check import check_extraction, failure_text
from .identity import Fingerprinter, row_fingerprint
from .text import ReaderUnavailable, StatementText, read_statement

__all__ = [
    # reading a file as text
    "ReaderUnavailable", "StatementText", "read_statement",
    # the model's part
    "MappingExtractor", "StatementExtractor", "TableReading", "table_reading",
    "read_statement_with", "read_with_retries", "DEFAULT_ATTEMPTS",
    "DEFAULT_CHUNK_LINES",
    # what is proposed
    "ExtractedRow", "ExtractionProposal", "SkippedLine", "parse_amount",
    "parse_date", "read_table_rows",
    # the gate, and its failures
    "check_extraction", "failure_text", "ExtractionRefused",
    "RemoteEndpointRefused",
    # row identity
    "Fingerprinter", "row_fingerprint",
]
