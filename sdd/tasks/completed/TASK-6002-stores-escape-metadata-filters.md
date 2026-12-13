# TASK-6002: Arango and Milvus stores escape metadata filter keys and values

**Feature**: FEAT-955 — Arango and Milvus stores escape metadata filters
**Spec**: `sdd/specs/stores-arango-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:5c9ac9251eef`

---

## Context

Ledger `issue:5c9ac9251eef` (vulnerability, major): `ArangoDBStore` and `MilvusStore` interpolate metadata
filter keys and values into AQL / Milvus expression text with f-strings, so an untrusted filter can change
the query. Implements spec §2 and §3 Module 1.

---

## Scope

- Arango: add `_safe_attribute_path` and `_aql_string`; use them in `_build_filter_conditions`,
  `delete_documents_by_filter` and `_find_existing_document`; name bind variables by position.
- Milvus: add `MilvusStore._quote_string`; use it in `_quote_value`, `_build_metadata_filter` and
  `delete_documents`.
- Write unit tests for every branch.

**NOT in scope**: typed comparison of non-string Arango values, `collection` / `view_name` / column
names, the `{id_column} in {ids}` Milvus expressions, the `asyncdb` driver, any handler file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-embeddings/src/parrot/stores/arango.py` | MODIFY | Key validation + value escaping |
| `packages/ai-parrot-embeddings/src/parrot/stores/milvus.py` | MODIFY | Key and value escaping |
| `packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `814393b375` (origin/dev).

### Verified Imports
```python
from typing import Any, Dict, List, Optional, Union, Callable, TYPE_CHECKING  # verified: packages/ai-parrot-embeddings/src/parrot/stores/arango.py:14
import uuid  # verified: arango.py:15
from typing import Any, Dict, List, Optional, Union, Callable  # verified: packages/ai-parrot-embeddings/src/parrot/stores/milvus.py:11
from parrot.stores.arango import ArangoDBStore  # verified: class defined in arango.py
from parrot.stores.milvus import MilvusStore  # verified: class defined in milvus.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot-embeddings/src/parrot/stores/arango.py
class ArangoDBStore(AbstractStore):
    async def delete_documents_by_filter(self, filter_dict: Dict[str, Any], collection: str = None, **kwargs) -> int:  # line 632
    async def _find_existing_document(self, ...):  # line 946; interpolates upsert_key (958) and metadata keys (977)
    def _build_filter_conditions(self, metadata_filters: Optional[dict]) -> Optional[List[str]]:  # line 995
    # vulnerable lines 1007-1011

# packages/ai-parrot-embeddings/src/parrot/stores/milvus.py
class MilvusStore(AbstractStore):
    async def delete_documents(self, documents=None, pk="source_type", values=None, table=None, schema=None, collection=None, **kwargs) -> int:  # line 563
    # vulnerable line 607: filter_expr = f'{self._metadata_column}["{pk}"] == "{val}"'
    def _build_metadata_filter(self, filter_dict: Dict[str, Any]) -> str:  # line 886
    @staticmethod
    def _quote_value(value: Any) -> str:  # line 921
```

### Does NOT Exist
- ~~`_safe_attribute_path`~~, ~~`_aql_string`~~, ~~`MilvusStore._quote_string`~~ — created by this task
- ~~`import re` in `arango.py`~~ — add it
- ~~`bind_vars` on `asyncdb` `vector_search`~~ — it accepts only `filter_conditions: List[str]`
- ~~`parrot/handlers/client_input.py`~~ — not on `dev`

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
      "path": "packages/ai-parrot-embeddings/src/parrot/stores/milvus.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-embeddings/src/parrot/stores/arango.py#ArangoDBStore._build_filter_conditions",
    "sym:packages/ai-parrot-embeddings/src/parrot/stores/milvus.py#MilvusStore._build_metadata_filter",
    "sym:packages/ai-parrot-embeddings/src/parrot/stores/milvus.py#MilvusStore._quote_value"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Arango values keep being rendered as string literals (`5` → `'5'`); only escaping is added.
- Milvus keeps its typed rendering of `bool`, `int`, `float`.
- A rejected Arango key raises `ValueError` before any query runs.
- Plain keys and values must produce exactly the text produced today.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import re` and the two helpers to `arango.py` — *why*: one place decides what a safe key and literal are.
2. Use them in the three Arango edit sites — *why*: every place a filter key or value reaches AQL text.
3. Add `_quote_string` to `MilvusStore` and use it in the three Milvus edit sites.
4. Create the test file.

### `packages/ai-parrot-embeddings/src/parrot/stores/arango.py` (MODIFY)
```python
# module level, after the imports
_ATTRIBUTE_PATH_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")

def _safe_attribute_path(key: Any) -> str:
    """Return ``key`` when it is a plain AQL attribute path, else raise ValueError."""
    if not isinstance(key, str) or not _ATTRIBUTE_PATH_RE.fullmatch(key):
        raise ValueError(f"Invalid filter key: {repr(key)[:80]}")
    return key

def _aql_string(value: Any) -> str:
    """Render ``value`` as an escaped single-quoted AQL string literal."""
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{text}'"

# occurrences: 1 (verified: grep -c 'def _build_filter_conditions(' arango.py)
# INSIDE `_build_filter_conditions` — replace the loop body (verified: arango.py:1004-1011)
        for key, value in metadata_filters.items():
            path = f"doc.{self.metadata_column}.{_safe_attribute_path(key)}"
            if isinstance(value, (list, tuple)):
                values_str = ", ".join(_aql_string(v) for v in value)
                conditions.append(f"{path} IN [{values_str}]")
            else:
                conditions.append(f"{path} == {_aql_string(value)}")

# occurrences: 1 (verified: grep -c 'async def delete_documents_by_filter(' arango.py)
# INSIDE `delete_documents_by_filter` — replace the loop (verified: arango.py:655-658)
        for index, (key, value) in enumerate(filter_dict.items()):
            var_name = f"filter_{index}"
            filter_conditions.append(f"doc.{_safe_attribute_path(key)} == @{var_name}")
            bind_vars[var_name] = value

# occurrences: 1 (verified: grep -c 'var_name = f"meta_{key}"' arango.py)
# INSIDE `_find_existing_document` — validate upsert_key (arango.py:958) and metadata keys (arango.py:975-978)
# FILL IN: same pattern, bind names `meta_<index>` — bounded by spec §2 Arango item 3
```
**Why**: `vector_search` takes condition strings only, so values on that path are escaped; the other two
paths already bind values and only need safe keys and bind names.

### `packages/ai-parrot-embeddings/src/parrot/stores/milvus.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _quote_value(value: Any) -> str:' milvus.py)
# BEFORE `_quote_value` (verified: milvus.py:920) — add
    @staticmethod
    def _quote_string(value: Any) -> str:
        """Render ``value`` as an escaped double-quoted Milvus string literal."""
        text = str(value).replace("\\", "\\\\").replace('"', '\\"')
        return f'"{text}"'

# REPLACE the last line of `_quote_value` (verified: milvus.py:927) with
        return MilvusStore._quote_string(value)

# occurrences: 1 (verified: grep -c 'def _build_metadata_filter(' milvus.py)
# INSIDE `_build_metadata_filter` — FILL IN: compute `field = f"{self._metadata_column}[{self._quote_string(key)}]"`
#   once per key and use it in the three branches — bounded by spec §2 Milvus item 2

# occurrences: 1 (verified: grep -c '== "{val}"' milvus.py)
# REPLACE milvus.py:607 with
                filter_expr = (
                    f"{self._metadata_column}[{self._quote_string(pk)}] == {self._quote_string(val)}"
                )
```

### `packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py` (CREATE)
```python
"""FEAT-955 TASK-6002 — Arango and Milvus stores escape metadata filter keys and values."""
from __future__ import annotations

import logging

import pytest

from parrot.stores.arango import ArangoDBStore
from parrot.stores.milvus import MilvusStore

# FILL IN: store builders via object.__new__, recording fakes for `_db` / `_connection`,
#          one test per bullet of spec §4 Unit Tests — bounded by spec §4
```

### FILL IN checklist
- [ ] `arango.py::ArangoDBStore._find_existing_document` — key validation; bounded by spec §2 Arango item 3
- [ ] `milvus.py::MilvusStore._build_metadata_filter` — key quoting; bounded by spec §2 Milvus item 2
- [ ] `test_store_filter_escaping.py` — test bodies; bounded by spec §4 Unit Tests

---

## Acceptance Criteria

- [ ] No filter value can terminate its string literal in either store
- [ ] An Arango key that is not an attribute path raises `ValueError` before any query runs
- [ ] A Milvus key is escaped inside its JSON-path string
- [ ] Plain keys and values produce the same text as before
- [ ] `ruff check` clean on the three files

---

## Validation Commands

- `pytest packages/ai-parrot-embeddings/tests/test_store_filter_escaping.py -q`
- `pytest packages/ai-parrot-embeddings/tests/test_store_backends_present.py -q`

---

## Test Specification

See spec §4 Unit Tests: one test per bullet.

---

## Agent Instructions

Work in the feature worktree (`parrot sdd worktree ensure --slug stores-arango-fixes --feature-id FEAT-955`),
verify the Codebase Contract, implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot-embeddings/src:packages/ai-parrot/src`, commit only the three listed files,
then close the task.

---

## Completion Note

**Completed by**: Claude (sdd-fix, actor agent:sdd-fix:84776869)
**Date**: 2026-12-04
**Notes**: Implemented in 6756ed102d and cf78348ca2. Arango: `_safe_attribute_path` + `_aql_string`, used in
`_build_filter_conditions`, `delete_documents_by_filter` and `_find_existing_document`; bind variables named by
position. Milvus: `_quote_string`, used for keys, string values and `delete_documents`. 55 tests pass across the
two contract files; `ruff check` reports only the 7 findings already on `dev` for the two store files.
The escape rules (AQL `\\` / `\'`, Milvus `\\` / `\"`) were checked against documentation, not against a
running ArangoDB or Milvus server.

**Deviations from spec**: one, from the independent review. `MilvusStore._quote_value` now raises `ValueError`
for a non-finite float (it rendered `nan` / `inf` as bare identifiers) and renders numbers from `int(value)` /
`float(value)` instead of `str(value)`. Not adopted: escaping control characters in string literals (parser
behaviour unverified, not an injection path). The test file subclasses `ArangoDBStore` because the class leaves
`delete_documents` abstract on `dev` (pre-existing, not fixed here).
