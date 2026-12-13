# TASK-6031: ArangoDBStore implements delete_documents

**Feature**: FEAT-963 — ArangoDBStore implements delete_documents
**Spec**: `sdd/specs/stores-arango-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:9d6a167a8ad2`

---

## Context

Ledger `issue:9d6a167a8ad2` (bug, major): `AbstractStore.delete_documents` is an `@abstractmethod` and
`ArangoDBStore` never implements it, so `ArangoDBStore(...)` raises `TypeError: Can't instantiate abstract class`.
Implements spec §2 and §3 Module 1.

---

## Scope

- Add `ArangoDBStore.delete_documents` with the `AbstractStore` signature, just before `delete_documents_by_filter`.
- Validate `pk` with `_safe_attribute_path`, bind the values, return the number of removed documents.
- Write unit tests that instantiate `ArangoDBStore` directly.

**NOT in scope**: `delete_documents_by_filter`, how `collection` is written into AQL, a connection guard, the
test-only subclasses in `test_contextual_arango.py` and `test_store_filter_escaping.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-embeddings/src/parrot/stores/arango.py` | MODIFY | Add `delete_documents` |
| `packages/ai-parrot-embeddings/tests/test_arango_delete_documents.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `cbad4170dc` (origin/dev).

### Verified Imports
```python
from typing import Any, Dict, List, Optional, Union, Callable, TYPE_CHECKING  # verified: packages/ai-parrot-embeddings/src/parrot/stores/arango.py:14
from .models import Document, SearchResult, DistanceStrategy  # verified: arango.py:25
from parrot.stores.arango import ArangoDBStore, _safe_attribute_path  # verified: arango.py:66, arango.py:32
from parrot.stores.models import Document  # verified: packages/ai-parrot/tests/unit/stores/test_contextual_arango.py:6
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/stores/abstract.py
class AbstractStore(ABC):
    @abstractmethod
    async def delete_documents(self, documents: Optional[Any] = None, pk: str = 'source_type', values: Optional[Union[str, List[str]]] = None, table: Optional[str] = None, schema: Optional[str] = None, collection: Optional[str] = None, **kwargs) -> int:  # line 494

# packages/ai-parrot-embeddings/src/parrot/stores/arango.py
def _safe_attribute_path(key: Any) -> str:  # line 32; ValueError for a non-path key
class ArangoDBStore(AbstractStore):  # line 66
    def __init__(self, database="_system", collection_name="documents", ..., metadata_column="metadata", ...):  # line 78; self._db = None, no connection
    async def delete_documents_by_filter(self, filter_dict: Dict[str, Any], collection: str = None, **kwargs) -> int:  # line 670
    # uses: results, error = await self._db.query(query, bind_vars=bind_vars)
```

### Does NOT Exist
- ~~`ArangoDBStore.delete_documents`~~ — created by this task (the bug)
- ~~a test that instantiates `ArangoDBStore` directly~~ — both existing Arango test files subclass it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-embeddings/src/parrot/stores/arango.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-embeddings/tests/test_arango_delete_documents.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-embeddings/src/parrot/stores/arango.py#ArangoDBStore",
    "sym:packages/ai-parrot-embeddings/src/parrot/stores/arango.py#ArangoDBStore.delete_documents_by_filter"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_safe_attribute_path(pk)` runs first: a bad key raises `ValueError` before any other work or query.
- `values` (not `None`) wins over `documents`; a `str` becomes a one-element list.
- Values taken from `documents`: skip documents without `pk` in their metadata or with a `None` value; keep order,
  drop duplicates.
- Neither given → `ValueError("Either 'documents' or 'values' must be provided")`; no values → warning + `0`, no query.
- Values are bound (`@values`), never written into AQL text.
- A truthy `error` from `_db.query` raises `RuntimeError(error)`; log and re-raise as `delete_documents_by_filter` does.

---

## Implementation Blueprint

### Steps (in order)
1. Insert `delete_documents` before `delete_documents_by_filter` in `arango.py`.
2. Create the test file.

### `packages/ai-parrot-embeddings/src/parrot/stores/arango.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def delete_documents_by_filter(' arango.py)
# INSERT immediately before `async def delete_documents_by_filter(` (arango.py:670)
    async def delete_documents(
        self,
        documents: Optional[List[Document]] = None,
        pk: str = 'source_type',
        values: Optional[Union[str, List[str]]] = None,
        table: Optional[str] = None,
        schema: Optional[str] = None,
        collection: Optional[str] = None,
        **kwargs
    ) -> int:
        # Google-style docstring: Args / Returns / Raises
        path = _safe_attribute_path(pk)
        collection = collection or table or self.collection_name
        # FILL IN: build delete_values per Key Constraints — bounded by spec §2 item 3
        # FILL IN: empty → warning + return 0 — bounded by spec §2 item 4
        query = f"""
        FOR doc IN {collection}
            FILTER doc.{self.metadata_column}.{path} IN @values
            REMOVE doc IN {collection}
            RETURN OLD
        """
        # FILL IN: run with bind_vars={"values": delete_values}, RuntimeError on error, count, log — spec §2 item 5
```

### `packages/ai-parrot-embeddings/tests/test_arango_delete_documents.py` (CREATE)
```python
"""FEAT-963 TASK-6031 — ArangoDBStore implements delete_documents."""
from __future__ import annotations

import pytest

from parrot.stores.arango import ArangoDBStore
from parrot.stores.models import Document

# FILL IN: a recording fake `_db` with async query(query, bind_vars) returning (results, error);
#          build the store with ArangoDBStore(collection_name="docs") — no subclass;
#          one test per bullet of spec §4 Unit Tests — bounded by spec §4
```

### FILL IN checklist
- [ ] `arango.py::ArangoDBStore.delete_documents` — body; bounded by spec §2
- [ ] `test_arango_delete_documents.py` — test bodies; bounded by spec §4 Unit Tests

---

## Acceptance Criteria

- [ ] `ArangoDBStore.__abstractmethods__` is empty; `ArangoDBStore()` instantiates without a subclass
- [ ] `delete_documents` removes documents whose metadata `pk` matches and returns the count
- [ ] A non-path `pk` raises `ValueError` before any query; values only ever appear in `bind_vars`
- [ ] `ruff check` reports no new finding on the two files

---

## Validation Commands

- `pytest packages/ai-parrot-embeddings/tests/test_arango_delete_documents.py -q`
- `pytest packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py -q`

---

## Test Specification

See spec §4 Unit Tests: one test per bullet.

---

## Agent Instructions

Work in the feature worktree (`parrot sdd worktree ensure --slug stores-arango-fixes-2 --feature-id FEAT-963`),
verify the Codebase Contract, implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot-embeddings/src:packages/ai-parrot/src`, commit only the two listed files,
then close the task with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed by**: Claude (sdd-fix, actor agent:sdd-fix:61fdc802)
**Date**: 2026-12-04
**Notes**: Implemented in 5d9a1c1b65 and 64ff7ebb93 (review fixes). `ArangoDBStore.delete_documents` now exists with
the `AbstractStore` signature: `pk` validated by `_safe_attribute_path` before anything else, values bound as
`@values`, `collection or table or self.collection_name`, removed count from `RETURN OLD`. `ArangoDBStore()`
instantiates directly. 25 tests in `test_arango_delete_documents.py` and 44 in `test_store_filter_escaping.py` pass
(plus the 4 of `packages/ai-parrot/tests/unit/stores/test_contextual_arango.py`), with
`PYTHONPATH=packages/ai-parrot-embeddings/src:packages/ai-parrot/src`. `ruff check` reports only the 5 findings already
on `dev` for `arango.py` (4× F401, 1× B905); the test file is clean and black-formatted. The AQL was checked against
the asyncdb 2.16.3 driver source, not against a running ArangoDB server.

Independent review: codex (`codex exec --sandbox read-only`, could not run tests in its sandbox; source and driver
inspection) and a Claude code-review subagent (ran the task tests: 19 passed at the time). Disposition:
- CONFIRM — zero matches raised `RuntimeError`: asyncdb's `query()` returns `([], "ArangoDB: No Data Found, code: 404")`
  for an empty cursor (verified in the installed driver). Now returns `0`; any other error still raises.
- CONFIRM — no connection guard: connects when `self._db is None`, as Postgres/Milvus do.
- CONFIRM — a dotted `pk` in `documents=` mode read the literal key while AQL used the nested path; extraction now
  walks the nested path.
- CONFIRM — empty derived values (`""`, `0`, `False`) are skipped, as in Postgres (`if value`) and Milvus (`if val`).
- REJECT — dotted `pk` should match a literal key like the siblings: every filter method of this store treats a dotted
  key as a nested attribute (FEAT-955), so the store stays self-consistent.
- REJECT — `collection` / `table` unvalidated in AQL text: spec non-goal (configuration, same as every method).
- REJECT — `values=5` raises `TypeError` from `list(5)`: same in both siblings; the signature types `values` as
  `str | List[str]`.

**Deviations from spec**: one. Spec §1 Non-Goals said "No connection guard"; the review showed the sibling stores
connect first, so the method now does `if self._db is None: await self.connection()` (only when there is something to
delete). Also beyond §2: zero-match handling for asyncdb's "No Data Found" error, nested-path extraction for a dotted
`pk`, and skipping empty derived values. Pre-existing and out of scope: `delete_documents_by_filter` raises on zero
matches for the same asyncdb reason (filed as `issue:fe73ab8f8218`).
