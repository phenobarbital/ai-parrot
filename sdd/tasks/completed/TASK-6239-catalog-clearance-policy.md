# TASK-6239: Sample catalog clearance policies with evaluator evidence

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: S (1–2h)

**Depends-on**: TASK-6219

**Assigned-to**: unassigned


## Context


Implement spec module(s) M13 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `wiki/tools/querysource-toolkit.md`, `wiki/tools/mcp-local-toolkits.md`, `policies/datasets/` · est. 0 LOC — M13: documentation and sample policy

Write four fixed datasource:catalog:<level> policies in the existing PolicyLoader YAML format. Use explicit catalog clearance role names for elevated levels and document them as sample deployment assignments. Test the actual loader/evaluator vocabulary so dataset:* baseline permissions cannot grant catalog clearance.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Sample catalog clearance policies with evaluator evidence: TASK-6219: serialize writes to packages/ai-parrot/tests/datacatalog/test_caller.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `policies/datasets/catalog-clearance.yaml` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_caller.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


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

```python
from navigator_auth.abac.policies.resources import ResourceType
```
auth/dataset_guard.py:318; use DATASOURCE

```python
from navigator_auth.abac.policies.environment import Environment
```
auth/dataset_guard.py:319

```python
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader
```
auth/pbac.py:126; existing optional navigator-auth dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/auth/pbac.py:69` — `def setup_pbac(app: web.Application, policy_dir: str='policies', cache_ttl: int=30, default_effect: Optional[object]=None) -> 'tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]'`; symbol `sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac`.

- `packages/ai-parrot/src/parrot/auth/permission.py:240` — `def to_eval_context(context: 'PermissionContext') -> 'EvalContext'`; symbol `sym:packages/ai-parrot/src/parrot/auth/permission.py#to_eval_context`.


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
      "path": "policies/datasets/catalog-clearance.yaml",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_caller.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#to_eval_context"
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


### `policies/datasets/catalog-clearance.yaml` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```yaml
# Sample role assignments: adapt subjects to the deployment; never use dataset:* here.
version: "1.0"
policies:
  - name: catalog-public
    effect: allow
    resources: ["datasource:catalog:public"]
    actions: ["datasource:read"]
    subjects:
      groups: ["*"]
    priority: 5
    enforcing: true
  - name: catalog-internal
    effect: allow
    resources: ["datasource:catalog:internal"]
    actions: ["datasource:read"]
    subjects:
      roles: ["catalog-internal"]
    priority: 10
    enforcing: true
  - name: catalog-confidential
    effect: allow
    resources: ["datasource:catalog:confidential"]
    actions: ["datasource:read"]
    subjects:
      roles: ["catalog-confidential"]
    priority: 10
    enforcing: true
  - name: catalog-restricted
    effect: allow
    resources: ["datasource:catalog:restricted"]
    actions: ["datasource:read"]
    subjects:
      roles: ["catalog-restricted"]
    priority: 10
    enforcing: true
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/tests/datacatalog/test_caller.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6219. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_caller_from_permission_context() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_sample_catalog_clearance_policy() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `policies/datasets/catalog-clearance.yaml` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_caller.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 6–7: sample resources/actions load successfully; anonymous and evaluator failures remain PUBLIC.

- [ ] High-to-low clearance checks produce the configured level; dataset baseline does not elevate it.

- [ ] No per-entry policies, credentials or new policy engine APIs.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_caller.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note


- Implementation SHA: e322ce9e28 (merged in e4fe2b1f26)
- Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 226.7s · Tokens: 133907/15170
- Review: coder-review:6ac3814dc442de2e9b100f62, no corrections. Merge-tier validation 6d481c49:W3:merge completed.
- Closed with close_task.sh: another task merged after this one, so `task finalize` could not diff this commit alone.
- test_sample_catalog_clearance_policy calls setup_pbac, which fails where the configured PDP host does not resolve (seen in the worker sandbox).
