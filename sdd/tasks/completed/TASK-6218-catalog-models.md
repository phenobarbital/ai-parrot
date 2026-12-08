# TASK-6218: Catalog entry, grant, and trusted sentinel

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: none

**Assigned-to**: unassigned


## Context


Implement spec module(s) M1 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `DatasourceSpec` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118`. Does NOT Exist `parrot.datacatalog` (query: `ls packages/*/src/parrot/datacatalog`; `grep -rn "class CatalogEntry" packages/*/src`) · est. ~110 LOC — M1: entry and grant models

Implement the four models, ordered confidentiality, denial exception, and private-class singleton. Validate names, connection references, payload secrets, tenant_key and source_tenant exactly as M1 specifies. Keep the grant definition before the DatasourceSpec import to support the later config integration without a cycle.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Catalog entry, grant, and trusted sentinel: Independent declared files; existing imports only; no shared mutable runtime resource..


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/datacatalog/models.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/datacatalog/__init__.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_models.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from __future__ import annotations
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
import re
```
standard library / installed project dependency

```python
from datetime import datetime
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from enum import IntEnum
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from typing import Any, Final
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from pydantic import BaseModel, ConfigDict, model_validator
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.tools.dataset_manager.config import DatasourceSpec
```
verified current source `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py`

```python
from .models import CatalogAccessDenied, CatalogEntry, CatalogGrant, Confidentiality, ResolvedEntry, TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
import pytest
```
standard library / installed project dependency

```python
from unittest.mock import AsyncMock, MagicMock
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118` — `DatasourceSpec = Annotated[`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasourceSpec`.


### Does NOT Exist


- `parrot.catalog` and `ResourceType.CATALOG` are not catalog APIs; do not invent them.

- A named connection registry is not provided. Resolve declared environment variable names only.

- Feature-created files and methods in this task do not exist in the verified baseline; follow the CREATE blocks and producer dependencies.

- `RequestScope.tenants` is not present before FEAT-989; core callers must not import server runtime modules.


## Complexity Contract


```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/models.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/__init__.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_models.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasourceSpec"
  ]
}
```


## Implementation Notes


Use async I/O and existing logging. Preserve existing behavior behind the explicit trusted sentinel; configuration never grants that sentinel. Dependencies are already in the workspace; do not install new libraries. Planning FILL IN markers are permitted here only; completed implementation must contain no placeholders.


## Implementation Blueprint


### Steps (in order)


1. Verify dependency outputs and the anchors below — because code may have moved after decomposition.

2. Apply each declared file block, preserving existing method arguments and return shapes — because callers rely on those contracts.

3. Complete the task-specific scope and acceptance cases — because both successful and denied paths must be observable.

4. Run only the listed validation commands with package PYTHONPATH set for the worktree — because the shared venv points at the main checkout.


### `packages/ai-parrot/src/parrot/datacatalog/models.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Catalog shapes, validation, and the code-only trusted sentinel."""
from __future__ import annotations
import re
from datetime import datetime
from enum import IntEnum
from typing import Any, Final
from pydantic import BaseModel, ConfigDict, model_validator

class Confidentiality(IntEnum):
    """Increasing access clearance."""
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3

class CatalogGrant(BaseModel):
    """Conjunctive agent filters; None means unrestricted within caller access."""
    model_config = ConfigDict(extra="forbid")
    categories: list[str] | None = None
    data_types: list[str] | None = None
    products: list[str] | None = None
    names: list[str] | None = None
    tenant: str | None = None

    def matches(self, entry: CatalogEntry) -> bool:
        """Check every configured filter against an entry."""
        # FILL IN: conjunctive matching, including empty lists (AC 10).
        raise NotImplementedError

# This position supports config.py importing CatalogGrant after its DatasourceSpec alias.
from parrot.tools.dataset_manager.config import DatasourceSpec  # noqa: E402

class CatalogEntry(BaseModel):
    """A curated descriptor without persisted credentials."""
    model_config = ConfigDict(extra="forbid")
    entry_id: str | None = None
    name: str
    tenant: str | None = None
    category: str
    data_type: str | None = None
    product: str | None = None
    confidentiality: Confidentiality = Confidentiality.INTERNAL
    description: str | None = None
    payload: DatasourceSpec
    connection_env: str | None = None
    tenant_key: str | None = None
    source_tenant: str | None = None
    metadata: dict[str, Any] | None = None
    refreshed_at: datetime | None = None
    is_active: bool = True
    version: int = 1
    owner: str | None = None

    @model_validator(mode="after")
    def _validate_catalog_fields(self) -> CatalogEntry:
        """Validate the M1 naming, secret, and tenant-binding invariants."""
        # FILL IN: exact M1 validation rules; never echo secret values.
        raise NotImplementedError

class ResolvedEntry(BaseModel):
    """One visible entry under its effective tenant and public name."""
    entry: CatalogEntry
    tenant: str | None
    exposed_name: str

class CatalogAccessDenied(PermissionError):
    """Data access denied without disclosing inaccessible entries."""

class _TrustedInternal:
    """Private marker for explicitly trusted in-process consumers."""

TRUSTED_INTERNAL: Final = _TrustedInternal()
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/src/parrot/datacatalog/__init__.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Curated dataset catalog contracts."""
from .models import (
    CatalogAccessDenied, CatalogEntry, CatalogGrant,
    Confidentiality, ResolvedEntry, TRUSTED_INTERNAL,
)

__all__ = [
    "CatalogAccessDenied", "CatalogEntry", "CatalogGrant",
    "Confidentiality", "ResolvedEntry", "TRUSTED_INTERNAL",
]
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/tests/datacatalog/test_models.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL

@pytest.mark.asyncio
async def test_entry_rejects_secrets_and_bad_names() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_entry_tenant_key_rules() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_grant_matches() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_no_catalog_denies_trusted_passes() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/datacatalog/models.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/datacatalog/__init__.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_models.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 1–3: reject invalid names and payload secrets; reject tenant_key on fixed-tenant or sql entries.

- [ ] CatalogGrant.matches intersects every non-None field; an empty list matches nothing.

- [ ] ResolvedEntry contains entry, effective tenant and exposed_name; sentinel authorization uses identity only.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_models.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6218
- Feature: data-catalog
- Implementation SHA: fb7b91952c4a897068e7ada555c021be9e13f281
- Closed at (UTC): 2026-12-08T02:31:32+00:00
- Fix commits: fb7b91952c4a897068e7ada555c021be9e13f281

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (attempt 1 kimi-k3 rejected: invalid DevelopmentOutput) · Duration: 692.5s · Tokens: n/a (attempt 1: 2342710/10506) · review fix: grant tenant pin keeps global entries (spec ambiguity, not model feedback) |
