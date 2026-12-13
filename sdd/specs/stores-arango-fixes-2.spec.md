---
type: feature
base_branch: dev
status: approved
projects: [ai-parrot-embeddings]
tags: [vector-stores, arango, ledger-fix]
e2e:
  policy: none
docs:
  policy: none
---

# Feature Specification: ArangoDBStore implements delete_documents

**Feature ID**: FEAT-963
**Date**: 2026-12-04
**Author**: Claude (sdd-fix)
**Status**: approved

## 1. Motivation & Business Requirements

### Problem Statement

Fix the one claimed issue of FixPlan group `fixgroup:39f32067f3f5`:
`issue:9d6a167a8ad2` (major bug, discovered from FEAT-955) — `AbstractStore` declares `delete_documents` as an
`@abstractmethod` (`packages/ai-parrot/src/parrot/stores/abstract.py:494`). `ArangoDBStore` defines
`delete_documents_by_filter` but not `delete_documents`, so `ArangoDBStore.__abstractmethods__ == {'delete_documents'}`
and `ArangoDBStore(...)` raises `TypeError: Can't instantiate abstract class`. Reproduced on `origin/dev`
`cbad4170dc`. Two test files work around it with a concrete subclass. The parent FEAT-955 is closed, so this is a new
spec. Authorization: the explicit `/sdd-fix --top 2` invocation, narrowed by the user to this group (both earlier groups
belong to the live FEAT-949 sdd-worker).

### Goals

- G1. `ArangoDBStore(...)` can be instantiated directly.
- G2. `ArangoDBStore.delete_documents` follows the `AbstractStore` signature and the semantics of the Postgres and Milvus
  stores: `pk` names a metadata key, explicit `values` win over values taken from `documents`, the return value is the
  number of removed documents.
- G3. No metadata key or value can inject AQL: the key goes through `_safe_attribute_path`, the values are bound.

### Non-Goals (explicitly out of scope)

- No change to `delete_documents_by_filter` (its `filter_dict` parameter name differs from the abstract `search_filter`;
  callers pass it positionally).
- No change to how `collection` / `table` is written into AQL text: it is configuration, as in every other method of
  the class.
- No connection guard: no `ArangoDBStore` data method calls `connection()` itself.
- The two test-only subclasses (`test_contextual_arango.py`, `test_store_filter_escaping.py`) stay; their override is
  harmless once the base method exists.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a1afdf7fc3a46990b9b5c557b31478c4b96cc97f4eda6d0f6d219b952d5f2bb2 evaluation_digest=sha256:3a9b6c39d962727e6ce4b49a4a5504836fd4dae06f5312077b18cdc456c2a7b8 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Add one method to `ArangoDBStore` in `packages/ai-parrot-embeddings/src/parrot/stores/arango.py`, placed just before
`delete_documents_by_filter`:

```python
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
```

1. `path = _safe_attribute_path(pk)` first, so a bad key raises `ValueError` before anything else runs.
2. `collection = collection or table or self.collection_name`; `schema` is accepted and ignored (Arango has none).
3. Values: when `values` is not `None`, a `str` becomes `[values]`, anything else `list(values)`. Otherwise, when
   `documents` is non-empty, collect `doc.metadata[pk]` for each document that has `pk` in its metadata with a value
   that is not `None`, without duplicates, in order. Otherwise raise
   `ValueError("Either 'documents' or 'values' must be provided")`.
4. No values → `self.logger.warning(...)` and return `0` without querying.
5. One AQL query, values bound:

   ```
   FOR doc IN {collection}
       FILTER doc.{self.metadata_column}.{path} IN @values
       REMOVE doc IN {collection}
       RETURN OLD
   ```

   via `results, error = await self._db.query(query, bind_vars={"values": delete_values})`. A truthy `error` raises
   `RuntimeError(error)`; the count is `len(results)` (`0` for an empty or `None` result). Log the count at info level;
   on failure log at error level and re-raise, as `delete_documents_by_filter` does.

### Integration Points

None. The method only completes the existing `AbstractStore` contract.

## 3. Module Breakdown

### Module 1 — `ArangoDBStore.delete_documents`

- Modify `packages/ai-parrot-embeddings/src/parrot/stores/arango.py`.
- Create `packages/ai-parrot-embeddings/tests/test_arango_delete_documents.py`.

## 4. Test Specification

### Unit Tests

Build the store with `ArangoDBStore(collection_name="docs")` — directly, no subclass (no network at construction) —
and replace `_db` with a fake whose async `query(query, bind_vars)` records its arguments and returns a configurable
`(results, error)` tuple.

- `ArangoDBStore.__abstractmethods__` is empty and `ArangoDBStore()` does not raise.
- `values="papers"` → one query with `FILTER doc.metadata.source_type IN @values`, `REMOVE doc IN docs`,
  `bind_vars == {"values": ["papers"]}`, and the return value equals the number of results.
- `values=["a", "b"]` and `pk="category"` → `doc.metadata.category`, `bind_vars["values"] == ["a", "b"]`.
- `documents=[...]` → values taken from metadata, de-duplicated, documents without `pk` or with `None` skipped.
- `values` wins over `documents` when both are given.
- `collection=` and `table=` override the collection name; `collection` wins over `table`.
- dotted `pk="source.kind"` is accepted; `pk="a == 1 || true"` raises `ValueError` and no query runs.
- a value containing `'` or AQL text never appears in the query text, only in `bind_vars`.
- neither `documents` nor `values` → `ValueError`; documents yielding no value → `0`, no query.
- the fake returns an error → `RuntimeError` propagates.
- a custom `metadata_column="meta"` is used in the filter path.

### Validation Contract

tests:
- packages/ai-parrot-embeddings/tests/test_arango_delete_documents.py
- packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py
markers: none

## 5. Acceptance Criteria

- `ArangoDBStore(...)` instantiates without a subclass.
- `delete_documents` removes documents whose metadata `pk` matches the given or derived values and returns the count.
- A metadata key that is not an attribute path is rejected before any query runs; values never appear in AQL text.
- The listed tests pass; `ruff check` reports no new finding on the two files.

## 6. Codebase Contract

Verified at `cbad4170dc` (origin/dev).

### Verified Imports

- `from typing import Any, Dict, List, Optional, Union, Callable, TYPE_CHECKING` — `packages/ai-parrot-embeddings/src/parrot/stores/arango.py:14`
- `from .models import Document, SearchResult, DistanceStrategy` — `arango.py:25`
- `from parrot.stores.arango import ArangoDBStore, _safe_attribute_path` — both defined in `arango.py` (lines 66, 32)
- `from parrot.stores.models import Document` — used by `packages/ai-parrot/tests/unit/stores/test_contextual_arango.py:6`

### Existing Class Signatures

- `AbstractStore.delete_documents(self, documents: Optional[Any] = None, pk: str = 'source_type', values: Optional[Union[str, List[str]]] = None, table: Optional[str] = None, schema: Optional[str] = None, collection: Optional[str] = None, **kwargs) -> int` — `packages/ai-parrot/src/parrot/stores/abstract.py:494` (`@abstractmethod`)
- `_safe_attribute_path(key: Any) -> str` — `arango.py:32`; raises `ValueError` for a non-path key.
- `ArangoDBStore.__init__(self, database="_system", collection_name="documents", ..., metadata_column="metadata", ...)` — `arango.py:78`; sets `self._db = None`, opens no connection.
- `ArangoDBStore.delete_documents_by_filter(self, filter_dict: Dict[str, Any], collection: str = None, **kwargs) -> int` — `arango.py:670`; uses `results, error = await self._db.query(query, bind_vars=bind_vars)`.
- `MilvusStore.delete_documents` — `packages/ai-parrot-embeddings/src/parrot/stores/milvus.py:564` (semantics reference).

### Does NOT Exist

- No `ArangoDBStore.delete_documents` (the bug).
- No test instantiates `ArangoDBStore` directly; both existing Arango test files subclass it.

### Edit Sites

| File | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot-embeddings/src/parrot/stores/arango.py | MODIFY | `async def delete_documents_by_filter(` | 1 |
| packages/ai-parrot-embeddings/tests/test_arango_delete_documents.py | CREATE | — | — |

## 7. Implementation Notes & Constraints

No new dependency. Keep the diff inside the two listed files. Behaviour change for integrators: code that relied on
`ArangoDBStore` being abstract (only test subclasses) keeps working.

## Consequences

<!-- decision-audit: input_digest=sha256:a1afdf7fc3a46990b9b5c557b31478c4b96cc97f4eda6d0f6d219b952d5f2bb2 evaluation_digest=sha256:3a9b6c39d962727e6ce4b49a4a5504836fd4dae06f5312077b18cdc456c2a7b8 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/484233214255/scratchpad/dev-clone/sdd/specs/stores-arango-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: arango, ledger-fix, vector-stores
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "arango",
      "ledger-fix",
      "vector-stores"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/484233214255/scratchpad/dev-clone/sdd/specs/stores-arango-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:3a9b6c39d962727e6ce4b49a4a5504836fd4dae06f5312077b18cdc456c2a7b8",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a1afdf7fc3a46990b9b5c557b31478c4b96cc97f4eda6d0f6d219b952d5f2bb2",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

## 10. Documentation

Policy: none. The method completes an existing abstract contract; public signatures are unchanged.

## Worktree Strategy

Use `.parrot/worktrees/feat-FEAT-963-stores-arango-fixes-2`, base `origin/dev`. One task.
