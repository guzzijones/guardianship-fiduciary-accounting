"""Trial: read a real statement through the model, gate it, and check the reading.

Not part of the test suite — this needs the network. It exists to answer two
questions by measurement:

1. does the model actually read the statement correctly, and
2. does the gate catch it when it does not?

The comparison is against the file's own ``Date``/``Amount`` columns, read here by
plain ``csv`` — deliberately *not* the engine's path, because the point is to
check the model's reading against something independent of it.

    .venv/bin/python scripts/try_extract.py FILE "Account label" \
        [--cache DIR] [--chunk N] [--attempts N]
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import time
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cached_llm import CachedClient                                 # noqa: E402

from guardianship_fiduciary_accounting.domain import (Account,       # noqa: E402
                                                      AccountKind)
from guardianship_fiduciary_accounting.ingest.extract import (       # noqa: E402
    ExtractionRefused, read_statement_with)
from guardianship_fiduciary_accounting.ingest.extract_check import (  # noqa: E402
    check_extraction)
from guardianship_fiduciary_accounting.ingest.text import read_statement  # noqa: E402
from guardianship_fiduciary_accounting.llm import model_from_env      # noqa: E402


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("label", nargs="?", default="")
    parser.add_argument("--cache", default=None,
                        help="directory of remembered replies (dev only)")
    parser.add_argument("--chunk", type=int, default=None)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--kind", default="checking")
    return parser.parse_args(argv[1:])


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    client = model_from_env()
    cache = None
    if args.cache:
        cache = CachedClient(client, args.cache)
        client = cache
    print("endpoint: %s  (local: %s)" % (client.endpoint, client.is_local))

    account = Account(id="trial", label=args.label or Path(args.file).stem,
                      kind=AccountKind(args.kind), institution="Trial")
    started = time.time()
    try:
        proposal = read_statement_with(
            client, args.file, account, allow_remote=True,
            attempts=args.attempts,
            **({"chunk_lines": args.chunk} if args.chunk else {}),
            on_chunk=lambda done, total: print("  chunk %d/%d" % (done, total),
                                               flush=True))
    except ExtractionRefused as refused:
        print("\nREFUSED after %d attempt(s):" % args.attempts)
        for check in refused.checks:
            print("  FAIL %s\n        %s" % (check.name, check.detail))
        if cache:
            print(cache.summary())
        return 1
    print("read %d rows, %d skips in %.1fs" % (len(proposal.rows),
                                               len(proposal.skipped),
                                               time.time() - started))

    print("\n-- the gate --")
    for check in check_extraction(proposal):
        print("  %s %s%s" % ("OK  " if check.ok else "FAIL", check.name,
                             "" if check.ok else "\n        %s" % check.detail))

    print("\n-- the reading, against the file itself --")
    compare(proposal, args.file)

    for row in proposal.rows[:4]:
        print("  line %-4s %s  %-13s %s"
              % (row.line, row.date, row.amount, row.description[:44]))
    if len(proposal.rows) > 6:
        print("  ...")
    for row in proposal.rows[-2:]:
        print("  line %-4s %s  %-13s %s"
              % (row.line, row.date, row.amount, row.description[:44]))
    print("opening=%s closing=%s" % (proposal.opening_balance,
                                     proposal.closing_balance))
    if proposal.notes:
        print("notes: %s" % proposal.notes[:500])
    if cache:
        print(cache.summary())
    return 0


def compare(proposal, path: str) -> None:
    """The model's rows against the file's own Date/Amount columns."""
    expected = _statement_rows(path)
    if expected is None:
        print("  (no Date/Amount columns to compare against)")
        return
    got = Counter((row.date.isoformat(), str(row.amount)) for row in proposal.rows)
    want = Counter((day.isoformat(), str(amount)) for day, amount in expected)
    print("  rows:     model %d, file %d" % (sum(got.values()), sum(want.values())))
    print("  totals:   model %s, file %s"
          % (_total(proposal.rows), _total_expected(expected)))
    if got == want:
        print("  exact:    EVERY row matches the file, by date and amount")
        return
    missing = want - got
    extra = got - want
    print("  MISMATCH: %d row(s) the file has and the model did not report"
          % sum(missing.values()))
    for (day, amount), count in list(missing.items())[:6]:
        print("      missing %s %s (x%d)" % (day, amount, count))
    for (day, amount), count in list(extra.items())[:6]:
        print("      invented %s %s (x%d)" % (day, amount, count))


def _statement_rows(path: str) -> list[tuple[date, Decimal]] | None:
    """(date, amount) from the file's own columns — plain csv, no engine."""
    if Path(path).suffix.casefold() not in {".csv", ".tsv", ".txt"}:
        return None
    raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    records = [row for row in csv.reader(io.StringIO(raw))
               if any(cell.strip() for cell in row)]
    if not records:
        return None
    header = [cell.strip().casefold() for cell in records[0]]
    day_at = next((i for i, name in enumerate(header) if "date" in name), None)
    amount_at = next((i for i, name in enumerate(header) if "amount" in name), None)
    if day_at is None or amount_at is None:
        return None
    rows: list[tuple[date, Decimal]] = []
    for record in records[1:]:
        if len(record) <= max(day_at, amount_at):
            continue
        day = _day(record[day_at])
        amount = _decimal(record[amount_at])
        if day is None or amount is None:
            continue
        rows.append((day, amount))
    return rows


def _day(text: str) -> date | None:
    for spelling in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text.strip(), spelling).date()
        except ValueError:
            continue
    return None


def _decimal(text: str) -> Decimal | None:
    cleaned = text.strip().replace(",", "").replace("$", "").replace(" ", "")
    if not cleaned:
        return None
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    cleaned = cleaned.strip("()")
    try:
        value = Decimal(cleaned.lstrip("+"))
    except InvalidOperation:
        return None
    return -value if negative else value


def _total(rows) -> Decimal:
    return sum((row.amount for row in rows), Decimal("0"))


def _total_expected(rows) -> Decimal:
    return sum((amount for _day, amount in rows), Decimal("0"))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
