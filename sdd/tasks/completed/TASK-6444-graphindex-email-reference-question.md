# TASK-6444: From MIME messages to "all the emails where Steven talked about Pokemon"

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6438, TASK-6440, TASK-6443
**Assigned-to**: unassigned

---

## Context

This is the question that started the feature. The test goes from bytes to the answer on both backends, so it fails if any
piece stops fitting with the others. Covers AC1, AC9 and AC12 of the spec.

---

## Scope

**Ladder**: R2 · test only: joins what TASK-6438, TASK-6440 and TASK-6443 created · no product code

- One parametrized fixture with both backends and a small synthetic mailbox.
- The reference question, pages, repeated and unordered loads, and emails that share an attachment.

**NOT in scope**: product code: when a test fails because of a fault in another task, report it in the Completion Note; do not fix it here.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/knowledge/graphindex/test_email_graph.py` | CREATE | reference question on both backends |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from parrot.knowledge.graphindex.crossing import EntityCondition, EntityQuery                     # TASK-6430
from parrot.knowledge.graphindex.extractors.email_message import EmailExtractor                   # TASK-6442, TASK-6443
from parrot.knowledge.graphindex.factory import make_stub_tenant_context                          # factory.py
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence
from parrot.knowledge.graphindex.persist_sqlite import SQLitePersistence
```

### Existing Signatures to Use
```python
EmailExtractor().extract(raw: bytes, *, origin=None) -> tuple[list[UniversalNode], list[UniversalEdge]]
SQLitePersistence(db_dir=tmp_path); PostgresPersistence(dsn, schema=...)
await persistence.persist_graph(ctx, nodes, edges)
await persistence.find_by_entities(ctx, EntityQuery(...)) -> EntityPage   # .total, .hits[].node, .next_cursor
# packages/ai-parrot/tests/knowledge/graphindex/test_temporal_postgres.py — fixture pg_persistence (:48): temporary schema, removed in its `finally`
```

### Does NOT Exist
- ~~a mailbox reader~~, ~~topics extracted by an LLM~~ — the text condition finds "Pokemon".
- ~~a shared Postgres fixture in `conftest.py`~~ — each Postgres test file has its own.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_email_graph.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence"
  ]
}
```

---

## Implementation Notes

- No real mail: build every message with `EmailMessage`.
- Skip only the Postgres parameter without `GRAPHINDEX_PG_DSN`; SQLite always runs.
- A quoted "Pokemon" in an answer of Steven counts as his text (spec §7 Known Shortcuts). Do not assert the opposite.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Write the mailbox and the fixture.
2. Write the tests — *why*: each one covers one promise of the spec.

### `packages/ai-parrot/tests/knowledge/graphindex/test_email_graph.py` (CREATE)
```python
"""Reference question of FEAT-1022: from MIME messages to every email where Steven talked about Pokemon."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from email.message import EmailMessage
from typing import Any

import pytest

from parrot.knowledge.graphindex.crossing import EntityCondition, EntityQuery
from parrot.knowledge.graphindex.extractors.email_message import EmailExtractor
from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence
from parrot.knowledge.graphindex.persist_sqlite import SQLitePersistence

PG_DSN = os.environ.get("GRAPHINDEX_PG_DSN")
GUIDE = b"guide of returns"
STEVEN = {f"email:p{i}@x" for i in range(5)} | {"email:june@x"}


def _mail(mid: str, sender: str, body: str, date: str, file: str | None = None) -> bytes:
    message = EmailMessage()
    message["Message-ID"], message["From"], message["To"] = f"<{mid}@x>", sender, "maria@x.com"
    message["Subject"], message["Date"] = "news", date
    message.set_content(body)
    if file:
        message.add_attachment(GUIDE, maintype="application", subtype="octet-stream", filename=file)
    return message.as_bytes()


MAILBOX = [
    *(
        _mail(f"p{i}", "Steven Smith <steven@x.com>", ("We sell Pokémon cards", "About POKEMON")[i % 2],
              f"Mon, {5 + i:02d} Jan 2026 10:00:00 +0000", f"guide-{i}.bin" if i < 2 else None)
        for i in range(5)
    ),
    _mail("june", "steven@x.com", "pokemon in june", "Mon, 01 Jun 2026 10:00:00 +0000"),
    _mail("maria", "Maria <maria@x.com>", "Steven told me about Pokemon", "Mon, 05 Jan 2026 10:00:00 +0000"),
    _mail("pikachu", "steven@x.com", "Pikachu rocks", "Mon, 05 Jan 2026 10:00:00 +0000"),
]


@pytest.fixture(params=["sqlite", "postgres"])
async def persistence(request: Any, tmp_path: Any) -> AsyncIterator[Any]:
    if request.param == "sqlite":
        yield SQLitePersistence(db_dir=tmp_path)
        return
    if not PG_DSN:
        pytest.skip("needs a disposable pgvector database in GRAPHINDEX_PG_DSN")
    backend = PostgresPersistence(PG_DSN, schema=f"graphindex_test_{uuid.uuid4().hex[:12]}")
    yield backend
    # FILL IN: remove the temporary schema and close the backend — bounded by the `finally` block of the fixture
    # `pg_persistence` in test_temporal_postgres.py (:48): same statements, same order, only for this schema


async def _load(persistence: Any, ctx: Any, messages: list[bytes]) -> None:
    extractor = EmailExtractor()
    for raw in messages:
        await persistence.persist_graph(ctx, *await extractor.extract(raw))

# FILL IN: the four tests below — bounded by the acceptance criteria
```
**Why**: the two ways of writing the word, the email of Maria and the one about Pikachu are the cases where a search by
similarity would fail.

### FILL IN checklist
- [ ] The cleanup of the Postgres parameter, inside `try/finally`
- [ ] The four tests

---

## Acceptance Criteria

- [ ] On both backends: find the person with `text="steven"` and `entity_type="person"`, then the question returns exactly
      the six emails of `STEVEN`, newest first, with `total == 6`
- [ ] With `limit=2`, three pages add up to the six without repetitions
- [ ] Loading the mailbox twice and in any order changes nothing: one version for each node on Postgres
- [ ] The two emails with the same file are the ones that contain the attachment node, each edge with its own file name
- [ ] No temporary schema is left in the test database
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_email_graph.py -q`

---

## Test Specification

```python
async def test_reference_question(persistence): ...            # AC1
async def test_pages_add_up(persistence): ...                  # AC2
async def test_repeated_and_unordered_loads(persistence): ...  # AC3; history() only on Postgres
async def test_emails_that_share_a_file(persistence): ...      # AC4: EntityCondition(any_of=[attachment], relation="contains")
```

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
9. **Close the task** with `parrot sdd task close TASK-6444 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6444
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: f80951365565e6c855b4044dc899b9fb17eb3971
- Closed at (UTC): 2026-12-14T22:54:22+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: glm5 · Backend: nova · Model: zai.glm-5 · Attempts: 1 · Duration: 255.83s · Tokens: 889884 in / 4404 out |
