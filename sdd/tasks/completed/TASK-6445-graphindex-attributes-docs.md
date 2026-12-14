# TASK-6445: Documentation — wiki/knowledge/graphindex.md, wiki/knowledge/graphindex/email-graph.md

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6441, TASK-6444
**Assigned-to**: unassigned

---

## Context

The chapter of spec §10, with `docs.policy: required`. `navigator-plugins` wrote its own retriever because nothing told its
authors what GraphIndex can do: this page is where they should find it.

---

## Scope

**Ladder**: R2 · reuses `wiki/knowledge/graphindex.md` and `sdd/templates/techwiki-page.md` · no product code

- Update the sections *Persistence Backends*, *Hybrid Retrieval* and *The Agent Toolkit* of `graphindex.md`, and add
  *Source Dates and Attributes*, *Entity Crossing* and *One Schema per Tenant*.
- Create `email-graph.md` from `sdd/templates/techwiki-page.md`.
- A test that runs the Python example of the new page.
- Run `parrot sdd techwiki check --spec sdd/specs/graphindex-attributes-temporal-crossing.spec.md --root .`

**NOT in scope**: generated reference pages; translations; other pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/graphindex.md` | MODIFY | dates, attributes, body, vectors, crossing, tenants, backends |
| `wiki/knowledge/graphindex/email-graph.md` | CREATE | from MIME messages to the reference question |
| `packages/ai-parrot/tests/knowledge/graphindex/test_email_graph_docs.py` | CREATE | the example of the page runs |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
# none: documentation
```

### Existing Signatures to Use
```python
# wiki/knowledge/graphindex.md — sections to change
## Persistence Backends                 # :243 — says that callers detect capabilities with hasattr(): now protocols
## Hybrid Retrieval (Postgres only)     # :301
## The Agent Toolkit                    # :354 — table "Temporal & hybrid (Postgres-backed durable plane only, FEAT-520)"
## Table of Contents                    # :18 — add the new sections
```

### Does NOT Exist
- ~~vectors or history on SQLite~~ — say clearly that only Postgres has them.
- ~~topics in `EmailExtractor`~~, ~~a mailbox reader~~ — say that the project brings them.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/knowledge/graphindex.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/knowledge/graphindex/email-graph.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_email_graph_docs.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Link modules as `[`EmailExtractor`](ref:parrot.knowledge.graphindex.extractors.email_message)`. The pages of §10 use
  `parrot.knowledge.graphindex.crossing` and `parrot.knowledge.graphindex.extractors.email_message`.
- A title with a hyphen hides broken references from the checker: write the titles without one.
- Copy the two tables of spec §2 (mapping and backends); do not describe them again in other words.
- Synthetic addresses only (`steven@x.com`).

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Create the new page — *why*: `graphindex.md` links to it.
2. Update `graphindex.md`.
3. Write the test and run the checker.

### `wiki/knowledge/graphindex/email-graph.md` (CREATE)
````markdown
---
title: Email graph
summary: Turn MIME messages into a GraphIndex graph and answer questions that need every matching email.
---

# Email graph

## Purpose

<!-- FILL IN: when to use a graph instead of vectors or PageIndex — bounded by spec §1 Motivation -->

## Public API

- [`EmailExtractor`](ref:parrot.knowledge.graphindex.extractors.email_message) — one MIME message to nodes and edges
- [`EntityQuery`, `EntityCondition`](ref:parrot.knowledge.graphindex.crossing) — the request of an entity crossing

## Configuration & Parameters

<!-- FILL IN: loader_extractor, max_attachment_bytes, origin; mapping tables of spec §2 -->

## Usage Examples

<!-- FILL IN: one ```python block that defines `async def main(folder)`: two messages, SQLitePersistence, the question -->

## Gotchas

<!-- FILL IN: spec §7 — forged headers, quoted text, topics, undated emails, the same PDF read by another process -->

## Related

- [GraphIndex](../graphindex.md) — the graph, its backends and the agent toolkit
- [PageIndex](../pageindex.md) — the tree of each PDF
````
**Why**: the example defines `main(folder)`, so the test can run it in a temporary directory.

### `wiki/knowledge/graphindex.md` (MODIFY)
```markdown
# FILL IN: disambiguate — edit each section by its heading (occurrences: 1 each, lines in the contract above). Content:
# Persistence Backends      -> the Backends table of spec §2; capabilities are protocols checked with isinstance
# Source Dates and Attributes (new, after Incremental Ingest) -> rules 1 to 5 of spec §2, domain_tags on nodes and edges
# Entity Crossing (new, after Hybrid Retrieval) -> EntityQuery example, total, pages
# Hybrid Retrieval          -> model argument, provider of GraphIndexEmbedder(model_type=...), vector size per schema
# One Schema per Tenant (new, after Persistence Backends) -> isolate_tenant, pool, existing data stays where it is
# The Agent Toolkit         -> find_by_entities (SQLite and Postgres); graph_hybrid_retrieve returns legs
```
**Why**: a reader compares backends first, so the table goes before the details.

### `packages/ai-parrot/tests/knowledge/graphindex/test_email_graph_docs.py` (CREATE)
```python
"""The Python example of wiki/knowledge/graphindex/email-graph.md runs as written."""

from __future__ import annotations

import re
from pathlib import Path

PAGE = Path(__file__).resolve().parents[5] / "wiki/knowledge/graphindex/email-graph.md"


async def test_example_runs(tmp_path: Path) -> None:
    code = re.search(r"`{3}python\n(.*?)`{3}", PAGE.read_text(encoding="utf-8"), re.S)
    assert code, "the page has no Python example"
    namespace: dict = {}
    exec(compile(code.group(1), str(PAGE), "exec"), namespace)  # noqa: S102 — our own documentation
    # FILL IN: `page = await namespace["main"](tmp_path)` — assert its total, the one that the page shows
```
**Why**: documentation that runs cannot promise something that does not exist.

### FILL IN checklist
- [ ] The four gaps of `email-graph.md`
- [ ] The six sections of `graphindex.md` and its table of contents
- [ ] The assertion of the test

---

## Acceptance Criteria

- [ ] `parrot sdd techwiki check --spec sdd/specs/graphindex-attributes-temporal-crossing.spec.md --root .` reports no warning
- [ ] The example of the page runs
- [ ] The page says what is only on Postgres, and what the extractor does not do
- [ ] No claim without a test: each behaviour named in the pages is covered by one of the earlier tasks
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_email_graph_docs.py -q`

---

## Test Specification

See `test_example_runs` above.

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug graphindex-attributes-temporal-crossing --feature-id FEAT-1022`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/graphindex-attributes-temporal-crossing.json`
4. **Verify the Codebase Contract** before writing code; if something changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** the acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` inside the worktree
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6445 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6445
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: be7b33267258bee35843e1d1145b09f640be628e
- Closed at (UTC): 2026-12-14T23:14:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku (native) · Backend: native · Model: haiku · Attempts: 1 · Duration: 244s · Tokens: 230980 total |
