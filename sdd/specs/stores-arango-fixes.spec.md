---
type: feature
base_branch: dev
status: approved
projects: [ai-parrot-embeddings]
tags: [security, vector-stores, arango, milvus]
e2e:
  policy: none
docs:
  policy: none
---

# Feature Specification: Arango and Milvus stores escape metadata filters

**Feature ID**: FEAT-955
**Date**: 2026-12-04
**Author**: Claude (sdd-fix)
**Status**: approved

## 1. Motivation & Business Requirements

### Problem Statement

Fix the one claimed issue of FixPlan group `fixgroup:7bcf753ee133`:
`issue:5c9ac9251eef` — `ArangoDBStore` and `MilvusStore` build query text by interpolating metadata
filter keys and values with f-strings. A filter value such as `x' || true || '` (Arango) or
`x" or 1 == 1 or "` (Milvus) changes the query, so a caller that forwards untrusted filters can read
or delete documents outside the intended filter. Authorization is the explicit `/sdd-fix` invocation.

### Goals

- G1. A metadata filter value can never leave its string literal in the generated AQL or Milvus
  expression.
- G2. A metadata filter key can never inject query text: Arango rejects a key that is not an attribute
  path; Milvus escapes the key inside its JSON-path string.
- G3. Filters that work today keep producing an equivalent query.

### Non-Goals (explicitly out of scope)

- No change to how non-string values are compared: Arango keeps rendering every value as a string
  literal; Milvus keeps its typed rendering of `bool`, `int` and `float`.
- No change to `collection`, `view_name` or column names, which are configuration, not filter input.
- No change to the `{id_column} in {ids}` expressions of `MilvusStore` (ids, not metadata filters).
- No change to `handlers/client_input.py`: it is not on `dev` (unmerged `stream-routes-identity` brief).
  Relaxing its rule is a follow-up for whoever lands that brief.
- No change to the `asyncdb` driver; `vector_search` accepts only condition strings, so values are
  escaped, not bound, on that path.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:067ea940a8454d6ac7cc002f9e3071d32cff72778df62d5440b9138ebc9ef77a evaluation_digest=sha256:0c13a752468bcdc2fa6aba65bf38232071ad9edb10ec81d1b3f0cb2f21f8790e rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Arango** (`stores/arango.py`) gets two module-level helpers:

- `_safe_attribute_path(key: Any) -> str` returns `key` when it is a `str` that fully matches
  `[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*`; otherwise it raises `ValueError` whose message
  does not echo more than `repr(key)[:80]`.
- `_aql_string(value: Any) -> str` returns `str(value)` with `\` doubled and `'` written as `\'`,
  wrapped in single quotes.

They are used at every place a filter key or value reaches query text:

1. `_build_filter_conditions`: `doc.<metadata_column>.<_safe_attribute_path(key)>` and
   `_aql_string(value)` for both the equality and the `IN [...]` form.
2. `delete_documents_by_filter`: the key goes through `_safe_attribute_path`; bind variables are named
   by position (`filter_0`, `filter_1`, ...) instead of `filter_<key>`. Values stay bound.
3. `_find_existing_document`: `upsert_key` and each `upsert_metadata_keys` entry go through
   `_safe_attribute_path`; metadata bind variables are named `meta_0`, `meta_1`, .... Values stay bound.

**Milvus** (`stores/milvus.py`) gets one static method, `MilvusStore._quote_string(value: Any) -> str`,
which returns `str(value)` with `\` doubled and `"` written as `\"`, wrapped in double quotes.

1. `_quote_value` returns `_quote_string(value)` for anything that is not `bool`, `int` or `float`.
2. `_build_metadata_filter` writes the key as `<metadata_column>[<_quote_string(key)>]` in its three
   branches.
3. `delete_documents` builds `<metadata_column>[<_quote_string(pk)>] == <_quote_string(val)>`.

### Integration Points

None. Public method signatures and return types are unchanged.

## 3. Module Breakdown

### Module 1 — Escaping in the two stores

- Modify `packages/ai-parrot-embeddings/src/parrot/stores/arango.py`.
- Modify `packages/ai-parrot-embeddings/src/parrot/stores/milvus.py`.
- Create `packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py`.

## 4. Test Specification

### Unit Tests

Build each store with `object.__new__(...)` and set only the attributes the method reads
(`metadata_column` / `_metadata_column`, `_id_column`, `collection_name`, `logger`, `_connected`,
a fake `_db` or `_connection` that records the query it receives).

Arango:

- plain key and value → `doc.metadata.category == 'news'`.
- value with `'` and `\` → both escaped, one condition, literal closed only at its end.
- list value → `IN ['a', 'b']`, each element escaped.
- non-string value `5` → `'5'` (unchanged behaviour).
- dotted key `a.b` → accepted; keys `a b`, `a'`, `a-b`, `1a`, `""`, `a..b`, a non-`str` key →
  `ValueError`.
- `None` and `{}` filters → `None`.
- `delete_documents_by_filter`: values are in `bind_vars` under `filter_0`, ...; the query text holds
  no value; a bad key raises `ValueError` and `_db.query` is not called.
- `_find_existing_document`: a bad `upsert_key` or metadata key raises `ValueError`.

Milvus:

- `_quote_value`: `'a"b'` → `"a\"b"`; `'a\\'` → `"a\\\\"` (backslash doubled); `True` → `true`;
  `5` → `5`; `1.5` → `1.5`.
- `_build_metadata_filter`: plain filter unchanged from today's output; key containing `"` escaped;
  list value → `(... or ...)`; `bool` value → `true` / `false`.
- `delete_documents(values=['x" or 1 == 1 or "'])`: the recorded filter is one equality whose literal
  contains the escaped payload.

### Validation Contract

tests:
- packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py
- packages/ai-parrot-embeddings/tests/test_store_backends_present.py
markers: none

### Test Data / Fixtures

No shared fixtures; each test builds its own store object.

## 5. Acceptance Criteria

- No metadata filter value can terminate its string literal in either store.
- An Arango filter key that is not an attribute path is rejected before any query runs.
- A Milvus filter key is escaped inside its JSON-path string.
- Filters with plain keys and values produce the same text as before.
- The listed tests pass; `ruff check` reports nothing on the three files.

## 6. Codebase Contract

Verified at `814393b375` (origin/dev).

### Verified Imports

- `from typing import Any, Dict, List, Optional, Union, Callable, TYPE_CHECKING` — `packages/ai-parrot-embeddings/src/parrot/stores/arango.py:14`
- `import uuid` — `arango.py:15`; `import asyncio` — `arango.py:16`
- `from typing import Any, Dict, List, Optional, Union, Callable` — `packages/ai-parrot-embeddings/src/parrot/stores/milvus.py:11`

### Existing Class Signatures

- `ArangoDBStore.delete_documents_by_filter(self, filter_dict: Dict[str, Any], collection: str = None, **kwargs) -> int` — `arango.py:632`
- `ArangoDBStore._build_filter_conditions(self, metadata_filters: Optional[dict]) -> Optional[List[str]]` — `arango.py:995`;
  vulnerable lines `arango.py:1007-1011`. Sole caller: `arango.py:720`.
- The existing-document lookup interpolates `upsert_key` at `arango.py:958` and metadata keys at `arango.py:977`.
- `MilvusStore.delete_documents(...)` — `milvus.py:563`; vulnerable line `milvus.py:607`.
- `MilvusStore._build_metadata_filter(self, filter_dict: Dict[str, Any]) -> str` — `milvus.py:886`;
  callers `milvus.py:522`, `milvus.py:655`, `milvus.py:777`.
- `MilvusStore._quote_value(value: Any) -> str` (static) — `milvus.py:921`.
- `asyncdb.drivers.arangodb.vector_search(..., filter_conditions: List[str] = None, ...)` takes no bind variables.

### Does NOT Exist

- No `_safe_attribute_path`, `_aql_string` or `MilvusStore._quote_string`.
- `import re` is not in `arango.py`: add it.
- `parrot/handlers/client_input.py` is not on `dev`.
- No existing test covers `_build_filter_conditions`, `_build_metadata_filter` or `_quote_value`.

### Edit Sites

| File | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot-embeddings/src/parrot/stores/arango.py | MODIFY | `def _build_filter_conditions(` | 1 |
| packages/ai-parrot-embeddings/src/parrot/stores/arango.py | MODIFY | `async def delete_documents_by_filter(` | 1 |
| packages/ai-parrot-embeddings/src/parrot/stores/arango.py | MODIFY | `var_name = f"meta_{key}"` | 1 |
| packages/ai-parrot-embeddings/src/parrot/stores/milvus.py | MODIFY | `def _quote_value(value: Any) -> str:` | 1 |
| packages/ai-parrot-embeddings/src/parrot/stores/milvus.py | MODIFY | `def _build_metadata_filter(` | 1 |
| packages/ai-parrot-embeddings/src/parrot/stores/milvus.py | MODIFY | `== "{val}"` | 1 |
| packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py | CREATE | — | — |

## 7. Implementation Notes & Constraints

No new dependency. Keep the diff inside the three listed files. Behaviour change for integrators:
an Arango metadata filter key with characters outside `[A-Za-z0-9_.]` now raises `ValueError`; such a
key already produced invalid or unintended AQL.

## Consequences

<!-- decision-audit: input_digest=sha256:067ea940a8454d6ac7cc002f9e3071d32cff72778df62d5440b9138ebc9ef77a evaluation_digest=sha256:0c13a752468bcdc2fa6aba65bf38232071ad9edb10ec81d1b3f0cb2f21f8790e rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/532298106388/scratchpad/dev-clone/sdd/specs/stores-arango-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: arango, milvus, security, vector-stores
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
      "milvus",
      "security",
      "vector-stores"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/532298106388/scratchpad/dev-clone/sdd/specs/stores-arango-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:0c13a752468bcdc2fa6aba65bf38232071ad9edb10ec81d1b3f0cb2f21f8790e",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:067ea940a8454d6ac7cc002f9e3071d32cff72778df62d5440b9138ebc9ef77a",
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

Policy: none. Internal security correction; public signatures are unchanged.

## Worktree Strategy

Use `.parrot/worktrees/feat-FEAT-955-stores-arango-fixes`, base `origin/dev`. One task.
