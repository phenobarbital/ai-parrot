# TASK-6222: SlugCatalog authorization and migration exception

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6221

**Assigned-to**: unassigned


## Context


Implement spec module(s) M5 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `SlugCatalog.get_allowed` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:202`; `TenantGuard` — verified: `catalog.py:119`; `forced_conditions` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:110`. No caller check exists: `_pre_execute` at `toolkit.py:860` only blocks the write tool · est. ~120 LOC — M5: QuerySource gate

Gate get_allowed and both public/tenant listing paths with the same per-call CatalogView after TenantGuard. Implement forced_tenant_conditions without retaining a caller view on SlugCatalog. A synchronous forced_tenant_conditions may read only a ContextVar result bound by the immediately preceding authorized lookup.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Existing fixtures this task MUST migrate** (moved here from TASK-6234 on 2026-12-08, because task-tier validation
runs them): in `packages/ai-parrot-tools/tests/querysource/test_catalog.py` and `test_catalog_tenant.py`, pass
`data_catalog=TRUSTED_INTERNAL` (`from parrot.datacatalog.models import TRUSTED_INTERNAL`) to every `SlugCatalog`
construction. Change nothing else in those two files.

**Parallelism**: SlugCatalog authorization and migration exception: TASK-6221: consume packages/ai-parrot/src/parrot/datacatalog/catalog.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` | CREATE | Acceptance tests |
| `packages/ai-parrot-tools/tests/querysource/test_catalog.py` | MODIFY | Fixture migration: `data_catalog=TRUSTED_INTERNAL` |
| `packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py` | MODIFY | Fixture migration: `data_catalog=TRUSTED_INTERNAL` |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.catalog import DataCatalog, CatalogView
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from parrot.datacatalog.caller import current_caller
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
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
from parrot_tools.querysource.catalog import SlugCatalog, TenantGuard
```
verified current source `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`


### Existing Signatures to Use


- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:61` — `class SlugRecord()`; symbol `sym:packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py#SlugRecord`.

- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:119` — `class TenantGuard()`; symbol `sym:packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py#TenantGuard`.

- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:153` — `class SlugCatalog()`; symbol `sym:packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py#SlugCatalog`.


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
      "path": "packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py#SlugRecord",
    "sym:packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py#TenantGuard",
    "sym:packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py#SlugCatalog"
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


### `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` (MODIFY)


- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:156`; occurrences: 1; exact anchor:
```text
    def __init__(self, dsn: str, guard: TenantGuard) -> None:
```
- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:202`; occurrences: 1; exact anchor:
```text
    async def get_allowed(self, slug: str, *, tenant: str | None = None) -> SlugRecord:
```
- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:208`; occurrences: 1; exact anchor:
```text
    async def list(
```

```python
from parrot.datacatalog.catalog import DataCatalog, CatalogView
from parrot.datacatalog.caller import current_caller
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
# Extend SlugCatalog.__init__: *, data_catalog: Any = None, allow_uncataloged: bool = False.
# Normalize the catalog once; test the sentinel by identity before from_config.
# Keep the existing guard and store lifecycle. Gate get_allowed and every list return path.
# ADD inside SlugCatalog; the result of the preceding async authorization must be request-local:
def forced_tenant_conditions(self, slug: str, *, tenant: str | None) -> dict[str, Any]:
    """Return forced template tenant conditions from the current authorized call."""
    # FILL IN: read only a ContextVar result, match slug/source tenant, return a fresh mapping.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot_tools.querysource.catalog import SlugCatalog, TenantGuard
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL

@pytest.mark.asyncio
async def test_slug_gate_matrix() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_slug_list_filtered() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_slug_tenant_is_program_slug() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_model_tenant_argument_checked() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 16–19b: None denies, trusted preserves TenantGuard behavior, catalogued-but-hidden never uses migration fallback.

- [ ] Check model tenant against effective memberships before accessing a tenant store; fixed entry tenant equals record.program_slug.

- [ ] Filter list before returning records; program prefixes in slug names never authorize.

- [ ] Uncatalogued fallback requires configured programs and, for authenticated callers, effective tenant membership; log each use.


## Validation Commands


- `pytest packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6222
- Feature: data-catalog
- Implementation SHA: 2275cbe34eac3d202f00ea172211282248f5460f
- Closed at (UTC): 2026-12-08T03:57:52+00:00
- Fix commits: 2275cbe34eac3d202f00ea172211282248f5460f

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 6 (2 fidelity_violation, 3 validation_failed before the fixture move, 1 merged) · feedback coder-feedback:945c97e65bd9e4633ac6107d · Scope changed: querysource fixture migration moved here from TASK-6234 · querysource tests green; the combined validation is red only on TASK-6226 database tests |
