# Agent instructions — `guardianship-fiduciary-accounting`

## Start here

Before working on this project, read [`PLAN.md`](PLAN.md). It holds the design
principles, the layout, the pipeline, and the **build order** — each phase is
gated and must not be skipped. [`README.md`](README.md) has the quickstart and
current status. All work follows the plan; if a change isn't covered by it,
raise it rather than quietly inventing a new direction.

The project also keeps its accumulated memory in an LLM-maintained wiki: start
at [`wiki/index.md`](wiki/index.md) and skim the tail of
[`wiki/log.md`](wiki/log.md). See **Project memory** below for how to maintain
it — keeping it current is part of the work, not an optional extra.

## Local-only golden test

`tests/test_golden_2026.py` is **gitignored** and is *not* part of the public
suite. It replays the real 2026 case — the actual account numbers, names and
addresses — against the sibling `guardianship2026/all_data.ods` to reproduce
the filed figures exactly. Run it only on a machine that holds that raw data
("need to know" basis); it skips itself when the reference files are absent.
Because it carries real case PII, it must never be committed — keep the
scrubbed placeholders for every other test.

## Hard rules

### Never catch the base exception

Do **not** catch `BaseException`. In particular:

- No bare `except:` — and no bare `except Exception:` used as a blanket net.
- Do not catch `KeyboardInterrupt`, `SystemExit`, or `GeneratorExit`; letting
  those propagate is a feature, not a bug.

Catch the **specific** exception(s) you can actually handle, and handle them.
Every `except` clause should name a concrete type (`ValueError`, `KeyError`,
`FileNotFoundError`, `urllib.error.URLError`, …) and either recover, translate
into a domain error, or add context before re-raising (`raise ... from exc`).
If you can't name the exception, you don't yet understand the failure — stop
and find out.

### No magic numbers

Do **not** scatter unexplained literals through the code. Any number or string
whose meaning isn't obvious at the point of use must be a **named constant**
(or a settings/config value), defined once and referenced everywhere.

- Give it a name that says *what it is*, and a comment/docstring that says
  *why* — provenance matters for fiduciary figures.
- Never hard-code a total. Report values are **derived** and the verifier
  recomputes them independently (see the "No hard-coded totals" principle in
  `PLAN.md`).
- This applies to non-obvious strings and identifiers too, not just numbers.

## Scope

These rules apply to all code in the repository — `src/`, `tests/`, and
`scripts/`. They are enforced in review the same way the verifier
gates the numbers.

## Project memory — the LLM wiki

This project keeps a persistent, LLM-maintained wiki in [`wiki/`](wiki/). It is
the project's long-term memory: design rationale, domain vocabulary, source
summaries, decisions, and the current synthesis. **You own it and keep it
current**; the human curates sources and asks the questions. Read
[`wiki/index.md`](wiki/index.md) to navigate and the tail of
[`wiki/log.md`](wiki/log.md) to see what happened recently.

### Three layers

- **Raw sources** — immutable inputs. The repository itself (`PLAN.md`,
  `README.md`, the `src/` tree), the sibling `guardianship2025/` /
  `guardianship2026/` harness, and any external documents filed under
  `wiki/raw/`. Read them; never edit them. See
  [`wiki/raw-layer.md`](wiki/raw-layer.md).
- **The wiki** (`wiki/**/*.md`) — written and maintained **by you**. Create and
  update pages; keep cross-links, the index, and the log consistent.
- **The schema** — this section: the conventions and the workflows below.

### Conventions

- **One page per file, globally unique kebab-case name**; cross-link with
  Obsidian wikilinks, e.g. `[[fingerprints]]`, `[[determinism-boundary]]`.
- **YAML frontmatter** on every page: `title`, `type`
  (`overview | source | entity | concept | decision`), `tags`, `updated`
  (`YYYY-MM-DD`), `sources`.
- **Folders**: `sources/` (one page per ingested source), `entities/` (things —
  accounts, providers, the domain model), `concepts/` (ideas — the determinism
  boundary, the verifier), `templates/` (page skeletons), `raw/` (immutable
  inputs). Top level: `index.md`, `log.md`, `overview.md`, `decisions.md`.
- **`log.md` is append-only**, newest at the bottom. Every entry starts with a
  fixed prefix so it stays greppable — `grep "^## \[" wiki/log.md | tail -5`:
  `## [YYYY-MM-DD] <op> | <title>`, where `<op>` ∈
  `setup | ingest | query | lint | decision`.
- **No PII.** Never write real account numbers, SSNs, or addresses into a wiki
  page.
- **No frozen totals in prose.** Cite the page or command that derives a figure;
  the verifier and the test suite are the authorities, the wiki is memory.

### Workflows

- **Ingest a source.** Read it; discuss the key takeaways with the human; write
  `sources/<name>.md` from [`wiki/templates/_template-source.md`](wiki/templates/_template-source.md);
  update every affected entity/concept page and `overview.md`; update
  `index.md`; append an `ingest` entry to `log.md`. One source may touch many
  pages — that is the point.
- **Answer a query.** Read `index.md` to locate pages, then the pages
  themselves; answer with `[[links]]` citations. If the answer is durable, **file
  it back** as a new page (or extend an existing one) and log a `query` entry —
  answers are knowledge too.
- **Lint periodically.** Health-check for contradictions, stale claims a newer
  source superseded, orphan pages, concepts mentioned but never defined, missing
  cross-links, and gaps a web search could fill. Fix what you can; append a
  `lint` entry listing the pages you touched.

### Keeping the wiki honest

The wiki is **memory, not a source of truth for numbers**. The verifier gate and
the test suite decide what is correct; if the wiki and the code disagree, the
code wins — then fix the wiki.
