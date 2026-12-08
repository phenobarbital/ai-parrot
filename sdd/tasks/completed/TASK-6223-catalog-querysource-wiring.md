# TASK-6223: QuerySource caller binding, pipelines, and configuration

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6219, TASK-6222

**Assigned-to**: unassigned


## Context


Implement spec module(s) M5 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `SlugCatalog.get_allowed` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:202`; `TenantGuard` — verified: `catalog.py:119`; `forced_conditions` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:110`. No caller check exists: `_pre_execute` at `toolkit.py:860` only blocks the write tool · est. ~120 LOC — M5: QuerySource gate

Thread data_catalog and allow_uncataloged through constructor and lazy SlugCatalog creation; bind caller on every _pre_execute. Merge tenant conditions after configured forced_conditions on execution and linked-source construction. Deny raw SQL, external and file pipeline nodes unless trusted, including when no catalog is configured.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Contract from TASK-6222**: `SlugCatalog.forced_tenant_conditions` raises `CatalogAccessDenied` unless the same task
just ran a successful `get_allowed` for that slug and tenant (never under `TRUSTED_INTERNAL`). Apply it for EVERY slug
that executes, including slugs referenced by pipelines, right after authorizing each one. `SlugCatalog.get` and
`list_programs` are not gated by themselves: no tool may expose them unfiltered.

**Existing tests may go red (expected — do NOT edit them)**: default deny breaks pre-existing tests that build a gated
toolkit without `data_catalog`; TASK-6234 to TASK-6237 migrate them. Edit ONLY the files listed under "Files to Create /
Modify": editing any other file rejects the whole delivery. Run only the listed Validation Commands.

**Parallelism**: QuerySource caller binding, pipelines, and configuration: TASK-6219: consume packages/ai-parrot/src/parrot/datacatalog/caller.py; TASK-6222: serialize writes to packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.caller import bind_caller
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.datacatalog.catalog import DataCatalog
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogGrant
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/tools/toolkit.py:144` — `async def _execute(self, **kwargs) -> Any`; symbol `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#ToolkitTool._execute`.

- `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:76` — `class QuerysourceToolkit(AbstractToolkit)`; symbol `sym:packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py#QuerysourceToolkit`.

- `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py:10` — `class QuerysourceToolkitConfig(BaseModel)`; symbol `sym:packages/ai-parrot-tools/src/parrot_tools/querysource/config.py#QuerysourceToolkitConfig`.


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
      "path": "packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/querysource/config.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#ToolkitTool._execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py#QuerysourceToolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/querysource/config.py#QuerysourceToolkitConfig"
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


### `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` (MODIFY)


- `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:99`; occurrences: 1; exact anchor:
```text
        multiquery_timeout: float = 600.0,
```
- `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:132`; occurrences: 1; exact anchor:
```text
            self._catalog = SlugCatalog(self._dsn or _qs.default_dsn(), self.guard)
```
- `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:860`; occurrences: 1; exact anchor:
```text
    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
```

```python
from parrot.datacatalog.caller import bind_caller
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import TRUSTED_INTERNAL
# Insert constructor keywords before **kwargs: data_catalog: Any = None, allow_uncataloged: bool = False.
# At SlugCatalog creation pass the normalized data_catalog and allow_uncataloged.
# At _pre_execute entry, before the existing write check:
bind_caller(kwargs.get("_permission_context"))
# FILL IN: reject allow_uncataloged without programs; preserve the trusted sentinel by identity.
# At execute_slug and _build_linked_source merge forced_tenant_conditions LAST.
# FILL IN: make raw/external/file pipeline validation default deny unless trusted.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py` (MODIFY)


- `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py:22`; occurrences: 1; exact anchor:
```text
    multiquery_timeout: float = 600.0
```

```python
from parrot.datacatalog.models import CatalogGrant
# ADD fields in QuerysourceToolkitConfig after multiquery_timeout:
data_catalog: CatalogGrant | None = None
allow_uncataloged: bool = False
# FILL IN: constructor/config consistency; JSON/YAML cannot express the trusted sentinel.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml` (MODIFY)


- `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml:13`; occurrences: 1; exact anchor:
```text
      allow_write: true       # exposes qs_save_multiquery (requires confirmation)
```

```yaml
# REPLACE the existing allow_write and allow_raw_sql values within init:
allow_write: false
allow_raw_sql: false
# data_catalog: {categories: [finance]}  # Provision matching catalog entries first.
# programs: [epson]                     # Explicit migration scope.
# allow_uncataloged: true               # Temporary, logged fallback for uncatalogued slugs only.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6222. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_slug_gate_matrix() -> None:
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 3, 16–22, 46: config accepts grants and rejects sentinel/string substitutes; allow_uncataloged requires programs.

- [ ] Template defaults allow_write and allow_raw_sql to false, documents migration options as comments.

- [ ] Direct calls and ToolkitTool calls agree for describe/execute/list/multiquery/linked construction; missing context is anonymous.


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



- Task: TASK-6223
- Feature: data-catalog
- Implementation SHA: 61de25b617b72bca9e579ad2a809ea4fa973746f
- Closed at (UTC): 2026-12-08T04:12:45+00:00
- Fix commits: 61de25b617b72bca9e579ad2a809ea4fa973746f

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 489.7s · feedback coder-feedback:73046399ef19e474df452ef1 · MERGE VALIDATION RED: querysource tests under default deny, to be migrated by TASK-6234/6235 (gate tests 11 passed) · ledger issue:ce069c380fa0 |
