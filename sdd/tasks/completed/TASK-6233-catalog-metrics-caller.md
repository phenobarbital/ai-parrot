# TASK-6233: MetricsToolkit caller propagation to QuerySource

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: S (1–2h)

**Depends-on**: TASK-6223

**Assigned-to**: unassigned


## Context


Implement spec module(s) M11 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R6 · reuses construction sites — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py:275`, `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py:139`, `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py:18`, `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:96`, `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py:173`, `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py:72` · est. ~25 LOC — M11: trusted consumers and MetricsToolkit

Bind the current permission context in MetricsToolkit._pre_execute and preserve its existing tenant binding. Pass querysource_kwargs data_catalog unchanged through _get_querysource; never exempt metrics.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: MetricsToolkit caller propagation to QuerySource: TASK-6223: serialize writes to packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.caller import bind_caller
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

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


- `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py:38` — `class MetricsToolkit(AbstractToolkit)`; symbol `sym:packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py#MetricsToolkit`.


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
      "path": "packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py#MetricsToolkit"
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


### `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py` (MODIFY)


- `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py:72`; occurrences: 1; exact anchor:
```text
            self._querysource = QuerysourceToolkit(**self._querysource_kwargs)
```

```python
from parrot.datacatalog.caller import bind_caller
# ADD inside _pre_execute after the existing super hook:
bind_caller(kwargs.get("_permission_context"))
# Preserve the existing _CALL_TENANT.set and _get_querysource forwarding:
# QuerysourceToolkit(**self._querysource_kwargs) already forwards data_catalog unchanged.
# FILL IN: regression assertions prove identity forwarding and internal direct-call authorization.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6222. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_slug_gate_matrix() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_metrics_toolkit_internal_querysource_is_gated() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 21: a direct internal execute_slug denies hidden data under the caller view.

- [ ] Authenticated/anonymous sequential and concurrent calls do not reuse another caller; configured catalog object identity is preserved.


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


Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 266.0s.
Reviewed with no corrections; catalog gate and handler tests pass.
The combined TASK-6230/6233 merge validation was RED only on querysource and linked-surface tests, which TASK-6234,
TASK-6235 and TASK-6237 migrate.
Closed with `close_task.sh`: the task merge was no longer HEAD after TASK-6230, so `finalize` could not run.
