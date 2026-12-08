# TASK-6235: QuerySource regression fixtures — batch 2

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: medium

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6223

**Assigned-to**: unassigned


## Context


Implement spec module(s) M12 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R6 · reuses every test and example that builds a gated toolkit · est. 0 LOC — M12: existing tests and examples

Migrate each declared constructor/helper to an explicit trusted sentinel for toolkit-internal tests or an in-memory catalog for authorization/configuration tests. Preserve tenant guard assertions, snapshots and public tool schemas.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**From the TASK-6223 review**: fake catalogs assigned to `toolkit._catalog` (for example in `test_toolkit_tenant.py`)
need a `forced_tenant_conditions(slug, *, tenant)` returning `{}`. Besides that, these tests only need
`data_catalog=TRUSTED_INTERNAL`.

**Parallelism**: QuerySource regression fixtures — batch 2: TASK-6223: consume packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py, packages/ai-parrot-tools/src/parrot_tools/querysource/config.py, packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_querysource_config.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py:60` — `class _Memory()`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py#_Memory`.

- `packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py:16` — `def fake_mq(fake_registry, monkeypatch)`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py#fake_mq`.

- `packages/ai-parrot-tools/tests/querysource/test_querysource_config.py:11` — `def test_schema()`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_querysource_config.py#test_schema`.

- `packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py:9` — `HAS_QS = importlib.util.find_spec("querysource") is not None`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py#HAS_QS`.

- `packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py:8` — `def tk(patched_qs)`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py#tk`.

- `packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py:14` — `class _Exc()`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py#_Exc`.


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
      "path": "packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_querysource_config.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py#_Memory",
    "sym:packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py#fake_mq",
    "sym:packages/ai-parrot-tools/tests/querysource/test_querysource_config.py#test_schema",
    "sym:packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py#HAS_QS",
    "sym:packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py#tk",
    "sym:packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py#_Exc"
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


### `packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py:81`; occurrences: 1; exact anchor:
```text
    tool_manager.register_toolkit(QuerysourceToolkit(dsn="postgres://fake"))
```
Constructor sites verified at lines 81, 134. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py:31`; occurrences: 1; exact anchor:
```text
async def test_policy_blocks_before_multiqs(fake_mq):
    tk = QuerysourceToolkit(dsn="postgres://fake", programs=["pokemon"])
    raw = {"queries": {"n": {"query": "select 1", "driver": "pg"}}}
```
Constructor sites verified at lines 32, 48, 53, 60, 69, 75, 79. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_querysource_config.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_querysource_config.py:18`; occurrences: 1; exact anchor:
```text
    kit = QuerysourceToolkit()
```
Constructor sites verified at lines 18, 46. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py:23`; occurrences: 1; exact anchor:
```text
    docs = await QuerysourceToolkit(dsn="postgres://unused").list_components(category="Operators")
```
Constructor sites verified at lines 23. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py:10`; occurrences: 1; exact anchor:
```text
        return QuerysourceToolkit(dsn="postgres://fake", **kw)
```
Constructor sites verified at lines 10. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py:78`; occurrences: 1; exact anchor:
```text
    """Create a toolkit with a catalog fake that records tenant-aware lookups."""
    toolkit = QuerysourceToolkit(dsn="postgres://fake")

```
Constructor sites verified at lines 79, 148, 190. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_querysource_config.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 47: all existing assertions remain meaningful under the default-deny constructor.

- [ ] Tests of default deny must not be changed into trusted success tests; test fakes accept the new constructor keywords.

- [ ] No production files or new test files are introduced.


## Validation Commands


- `pytest packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py packages/ai-parrot-tools/tests/querysource/test_querysource_config.py packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6235
- Feature: data-catalog
- Implementation SHA: bf4122970540cc8516a625424c1e8960f72efc00
- Closed at (UTC): 2026-12-08T05:32:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 305.7s · merge validation green |
