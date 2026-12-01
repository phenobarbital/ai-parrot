# TASK-5783: Glossary plane — GlossaryStore and GlossaryService (terms + bank)

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5780, TASK-5782
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. The persistent side of a glossary plane: a `SQLiteWikiStore` specialisation in its own
directory (template: `LedgerStore` / `SchemaStore`) and the service every caller uses to add, read, list,
deprecate and remove terms. Every mutation bumps a version stamp and rewrites `bank.json`, which is the only
thing the detection path reads.

---

## Scope

- Create `glossary/store.py`: `GlossaryStore(SQLiteWikiStore)` with `glossary_transaction` (creates the
  `glossary_gaps` table on first use) and `write_term` (page + attrs + outgoing glossary edges, atomically).
- Create `glossary/service.py`: `GlossaryService` with `from_root`, `from_dir`, `store`, `plane_dir`,
  `layer`, `source_dir`, `version`, `add_term`, `get_term`, `list_terms`, `list_term_sources`,
  `remove_term`, `deprecate_term`, `compile_bank`, `rebuild_bank`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py`.

**NOT in scope**: gap-queue methods (TASK-5785 adds them to this service), Markdown sync (TASK-5786),
any CLI or MCP surface.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/store.py` | CREATE | `GlossaryStore` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py` | CREATE | `GlossaryService` |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.store import SQLiteWikiStore, SQLitePragmaPolicy, WikiPageRecord   # store.py:1265, :279, :606
from parrot.knowledge.wiki.project import find_shared_root, load_effective_config, sqlite_policy_from_config
#   verified: parrot/knowledge/wiki/schema/service.py imports these three names from project
from parrot.knowledge.wiki.glossary.models import (                                          # TASK-5780
    GlossaryTerm, BankEntry, AliasBank, GlossaryLayer, TermStatus, TERM_CATEGORY, REL_RELATED, REL_DEFINES,
    ATTR_SOURCE_FILE, term_id_for, term_to_page, page_to_term,
)
from parrot.knowledge.wiki.glossary.bank import load_bank, write_bank                        # TASK-5782
from parrot.knowledge.wiki.glossary.locations import DB_NAME                                 # TASK-5782
from parrot.knowledge.wiki.glossary.matcher import normalize_text                            # TASK-5781
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/store.py
class SQLiteWikiStore(BaseWikiStore):                                                  # line 1265
    def __init__(self, db_path: str | Path, wiki_name: str = "", *, read_only: bool = False,
                 sqlite_policy: SQLitePragmaPolicy | None = None, persistent_writer: bool = False) -> None  # 1317
    async def _write(self, operation: str) -> AsyncIterator[aiosqlite.Connection]      # 1893 (asynccontextmanager)
    async def _upsert_pages_conn(self, conn, pages: list[WikiPageRecord]) -> None      # 2302 — also replaces page_attrs
    async def _insert_edges_conn(self, conn, edges: list[tuple]) -> None               # 2369 — INSERT OR REPLACE
                                                                                       #   edges (src, dst, rel, provenance)
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]   # 938
    async def get_attrs(self, concept_id: str) -> dict[str, str]                       # 891
    async def list_pages(self, category: Optional[str] = None, limit: int = 100,
                         origin: Optional[list[str]] = None) -> list[dict[str, Any]]   # 941 — pass a large limit
    async def delete_page(self, concept_id: str) -> bool                               # 931 — deletes edges src OR dst
    async def get_meta(self, key: str) -> Optional[str]                                # 1031
    async def set_meta(self, key: str, value: str) -> None                             # 1045

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/store.py:58 — transaction template
    @asynccontextmanager
    async def ledger_transaction(self, operation: str):
        async with self._write(operation) as conn:
            await conn.execute("CREATE TABLE IF NOT EXISTS ledger_state (...)")
            yield conn

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:60 — from_root template
    shared_root = find_shared_root(root) or (root or Path.cwd()).resolve()
    config = load_effective_config(shared_root).config
    plane_dir = config.schema_path(shared_root); plane_dir.mkdir(parents=True, exist_ok=True)
    store = SchemaStore(plane_dir / "schema.db", wiki_name="schema", sqlite_policy=sqlite_policy_from_config(config))

# packages/ai-parrot/src/parrot/knowledge/wiki/project.py (TASK-5782 adds)
    glossary_source: str = "wiki/glossary";  def glossary_path(self, root: Path) -> Path
```

### Does NOT Exist
- ~~`GlossaryStore`, `GlossaryService`~~ — created here.
- ~~A store API that deletes only a page's *outgoing* edges~~ — `delete_page` deletes edges in both directions;
  `write_term` runs its own `DELETE FROM edges WHERE src = ? AND rel IN (...)` inside the transaction.
- ~~A glossary-specific SQLite pragma setting~~ — always `sqlite_policy_from_config(config)`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/store.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore._write",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore._upsert_pages_conn",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore._insert_edges_conn",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#find_shared_root",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#load_effective_config",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#sqlite_policy_from_config"
  ]
}
```

---

## Implementation Notes

### Decided rules
- **Version stamp**: meta key `glossary_version`; a new value on every mutation (`time.time_ns()` as a string).
- **Name collision**: adding a term whose `normalize_text(name)` equals that of an existing term with a
  *different* id is allowed only when both carry a `sense`; otherwise raise `ValueError` naming the existing
  id ("give both senses a `sense`"). Re-adding the same id is an update. Aliases shared between different
  names are allowed (that is how one alias gets several senses).
- **Bank compile**: one `BankEntry` per term (active and deprecated), `layer=self.layer`, `related` copied.
  `aliases`: for a normal term, `normalize_text` of the name and of every alias, de-duplicated, order kept;
  for a `case_sensitive` term, the stripped original name and aliases (case kept) — the matcher compares
  those against original tokens. Sort entries by term id so the file is deterministic.
- **Edges**: `(term_id, related_id, "related_term", "asserted")` and `(term_id, target, "defines", "asserted")`.
- **Writes** run inside `glossary_transaction`; `WikiStoreBusy` propagates to the caller.
- **Planes are created only by an explicit write**: `from_root` creates the directory (the CLI uses it to add);
  callers that must not create a plane (the MCP server, TASK-5788) check for `glossary.db` before calling it.
- `source_dir`: `shared_root / config.glossary_source` for `from_root`; `None` for `from_dir`.

---

## Implementation Blueprint

### Steps (in order)
1. Create `store.py` — *why*: one atomic write for page, attrs and outgoing glossary edges.
2. Create `service.py` with the constructors and the term methods — *why*: the only writer of a plane.
3. Implement `compile_bank` / `rebuild_bank` and call `rebuild_bank` after every mutation — *why*: the
   detection path reads only `bank.json`.
4. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/store.py` (CREATE)
```python
"""SQLite store for one glossary plane (FEAT-917)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

import aiosqlite

from parrot.knowledge.wiki.glossary.models import REL_DEFINES, REL_RELATED
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord

_GAPS_DDL = (
    "CREATE TABLE IF NOT EXISTS glossary_gaps ("
    " token TEXT PRIMARY KEY, count INTEGER NOT NULL, first_seen TEXT NOT NULL,"
    " last_seen TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open')"
)


class GlossaryStore(SQLiteWikiStore):
    """SQLiteWikiStore specialisation for glossary.db: adds the glossary_gaps table."""

    @asynccontextmanager
    async def glossary_transaction(self, operation: str) -> AsyncIterator[aiosqlite.Connection]:
        """Yield a connection inside ``_write(operation)``; creates glossary_gaps on first use.

        Propagates WikiStoreBusy unchanged.
        """
        async with self._write(operation) as conn:
            await conn.execute(_GAPS_DDL)
            yield conn

    async def write_term(self, page: WikiPageRecord, edges: list[tuple]) -> None:
        """Upsert ``page`` (with its attrs) and replace its outgoing glossary edges, atomically."""
        async with self.glossary_transaction("glossary_write_term") as conn:
            await self._upsert_pages_conn(conn, [page])
            await conn.execute(
                "DELETE FROM edges WHERE src = ? AND rel IN (?, ?)", (page.concept_id, REL_RELATED, REL_DEFINES)
            )
            if edges:
                await self._insert_edges_conn(conn, edges)
```
**Why this shape**: copies `LedgerStore.ledger_transaction`; `write_term` exists because `delete_page` would
also drop other terms' incoming `related_term` edges.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py` (CREATE)
```python
"""GlossaryService — the only writer of a glossary plane (FEAT-917)."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from parrot.knowledge.wiki.glossary.bank import load_bank, write_bank
from parrot.knowledge.wiki.glossary.locations import DB_NAME
from parrot.knowledge.wiki.glossary.matcher import normalize_text
from parrot.knowledge.wiki.glossary.models import (
    ATTR_SOURCE_FILE, REL_DEFINES, REL_RELATED, TERM_CATEGORY, AliasBank, BankEntry, GlossaryLayer,
    GlossaryTerm, TermStatus, page_to_term, term_id_for, term_to_page,
)
from parrot.knowledge.wiki.glossary.store import GlossaryStore
from parrot.knowledge.wiki.project import find_shared_root, load_effective_config, sqlite_policy_from_config

VERSION_META_KEY = "glossary_version"
_LIST_LIMIT = 100_000


class GlossaryService:
    """Add, read, list, deprecate and remove terms of one plane; keep its bank.json current."""

    def __init__(self, store: GlossaryStore, plane_dir: Path, *, layer: GlossaryLayer = "repo",
                 source_dir: Path | None = None) -> None:
        self._store = store
        self.plane_dir = plane_dir
        self.layer = layer
        self.source_dir = source_dir
        self.logger = logging.getLogger(__name__)

    @classmethod
    def from_root(cls, root: Path | None = None) -> "GlossaryService":
        """Open (creating) the repository plane at config.glossary_path(find_shared_root(root))."""
        # FILL IN: mirror SchemaPlaneService.from_root; source_dir = shared_root / config.glossary_source
        raise NotImplementedError

    @classmethod
    def from_dir(cls, plane_dir: Path, *, layer: GlossaryLayer = "repo", read_only: bool = True) -> "GlossaryService":
        """Open a plane at an explicit directory; creates it only when read_only is False."""
        # FILL IN: mkdir only when not read_only; GlossaryStore(plane_dir / DB_NAME, wiki_name="glossary", read_only=...)
        raise NotImplementedError

    @property
    def store(self) -> GlossaryStore:
        return self._store

    async def version(self) -> str:
        """Current glossary_version meta value ('' for an empty plane)."""
        return await self._store.get_meta(VERSION_META_KEY) or ""

    async def add_term(self, term: GlossaryTerm, *, asserted_by: str | None = None,
                       source_file: str | None = None) -> str:
        """Upsert the term page, attrs and edges; bump version; rewrite the bank. Returns the term id.

        Raises:
            ValueError: On a name collision without senses (see Implementation Notes).
        """
        # FILL IN: collision check against list_terms(); term_to_page(term, asserted_by=..., extra_attrs=
        #   {ATTR_SOURCE_FILE: source_file} if source_file else None); edges; store.write_term; _bump()
        raise NotImplementedError

    async def get_term(self, ref: str) -> GlossaryTerm | None:
        """Resolve ``ref`` as a term id, then canonical name, then alias (via the compiled bank)."""
        raise NotImplementedError  # FILL IN

    async def list_terms(self, *, status: TermStatus | None = None) -> list[GlossaryTerm]:
        raise NotImplementedError  # FILL IN: list_pages(category=TERM_CATEGORY, limit=_LIST_LIMIT) + get_attrs

    async def list_term_sources(self) -> dict[str, str]:
        """``{term_id: source_file}`` for terms that carry the source_file attr."""
        raise NotImplementedError  # FILL IN

    async def remove_term(self, term_id: str) -> bool:
        raise NotImplementedError  # FILL IN: delete_page; _bump() when deleted

    async def deprecate_term(self, term_id: str, *, replaced_by: str | None = None) -> bool:
        raise NotImplementedError  # FILL IN: get, set status/replaced_by, add_term (keep source_file)

    async def compile_bank(self) -> AliasBank:
        """Build the bank from the plane (active and deprecated terms)."""
        raise NotImplementedError  # FILL IN: rules in Implementation Notes

    async def rebuild_bank(self) -> Path:
        """Recompile and atomically rewrite bank.json; returns its path."""
        bank = await self.compile_bank()
        return write_bank(self.plane_dir, bank.model_dump(mode="json"))

    async def _bump(self) -> None:
        await self._store.set_meta(VERSION_META_KEY, str(time.time_ns()))
        await self.rebuild_bank()
```
**Why this shape**: public names and signatures are spec §3 Module 3, plus the decided additions
`source_dir`, `source_file=` and `list_term_sources` that TASK-5786 needs so it never has to edit this file.

### FILL IN checklist
- [ ] `from_root` / `from_dir` — template above; `from_dir(read_only=True)` never creates files
- [ ] `add_term` — collision rule, edges, write, bump
- [ ] `get_term` / `list_terms` / `list_term_sources` / `remove_term` / `deprecate_term`
- [ ] `compile_bank` — normalized vs case-kept aliases, deterministic order
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `add_term` creates the page (category `term`), attrs and edges, bumps `glossary_version` and rewrites
      `bank.json`; `load_bank(plane_dir)` then contains the term.
- [ ] Editing a term's `related` replaces its outgoing edges and keeps other terms' edges pointing at it.
- [ ] `get_term` resolves by id, by name and by alias.
- [ ] Name collision without senses raises `ValueError`; with senses on both, both are stored.
- [ ] `remove_term` and `deprecate_term` bump the version; a deprecated term stays in the bank with its status.
- [ ] `from_dir(path, read_only=True)` on a missing directory creates nothing.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py
import pytest

from parrot.knowledge.wiki.glossary.bank import load_bank
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService


@pytest.fixture
def service(tmp_path):
    return GlossaryService.from_dir(tmp_path / "plane", layer="shared", read_only=False)


async def test_add_term_writes_bank(service):
    term_id = await service.add_term(GlossaryTerm(name="Sábana", definition="Weekly report.", aliases=["weekly sheet"]))
    assert term_id == "term:sabana"
    bank = load_bank(service.plane_dir)
    assert bank["entries"][0]["aliases"] == ["sabana", "weekly sheet"]
    assert bank["entries"][0]["layer"] == "shared"
    assert await service.version()


async def test_edges_replaced_not_dropped(service):
    await service.add_term(GlossaryTerm(name="A", definition="a", related=["term:b"]))
    await service.add_term(GlossaryTerm(name="B", definition="b", related=["term:a"]))
    await service.add_term(GlossaryTerm(name="A", definition="a", related=[]))
    # FILL IN: assert A has no outgoing related_term edge and B -> A still exists (store.neighbors / dump_edges)


async def test_get_term_by_id_name_alias(service):
    await service.add_term(GlossaryTerm(name="Fast Lane", definition="x", aliases=["fl-path"]))
    for ref in ("term:fast-lane", "fast lane", "FL-PATH"):
        assert (await service.get_term(ref)).name == "Fast Lane"


async def test_name_collision(service):
    await service.add_term(GlossaryTerm(name="Lane", definition="x"))
    with pytest.raises(ValueError):
        await service.add_term(GlossaryTerm(name="Lane", sense="road", definition="y"))


async def test_read_only_from_dir_creates_nothing(tmp_path):
    GlossaryService.from_dir(tmp_path / "missing")
    assert not (tmp_path / "missing").exists()
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5780 and TASK-5782 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress` and commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5783 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-luna
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 (gpt-5.6-terra delivered nothing, citing the read-only constructor) · Duration: 637s · Tokens: n/a. Review fixes aa5df76e10: real-constructor handle for a missing plane, name-before-alias lookup, source_file kept on deprecate-by-name; 10 plane tests pass. Feedback recorded: bypass-constructor-private-state, ref-resolution-precedence.

**Deviations from spec**: adds GlossaryStore.unbuilt() so from_dir(read_only=True) works on a missing plane
