# TASK-6238: Migrate data-access examples to explicit catalogs

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: pending

**Priority**: medium

**Estimated effort**: S (1–2h)

**Depends-on**: TASK-6223, TASK-6236

**Assigned-to**: unassigned


## Context


Implement spec module(s) M12 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R6 · reuses every test and example that builds a gated toolkit · est. 0 LOC — M12: existing tests and examples

Update each example constructor and README snippet with a declarative data_catalog grant and explain provisioning entries. Use empty grant {} when no category is declared by the example; do not invent tenant identities or secrets. Add a static constructor smoke assertion to the existing agent test module for these example paths.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Migrate data-access examples to explicit catalogs: TASK-6223: consume packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py, packages/ai-parrot-tools/src/parrot_tools/querysource/config.py, packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml; TASK-6236: serialize writes to packages/ai-parrot/tests/bots/database/test_database_agent.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `examples/a2ui/dashboard.py` | MODIFY | Scoped module deliverable |

| `examples/a2ui/server.py` | MODIFY | Scoped module deliverable |

| `examples/a2ui_finance/finance_dashboard.py` | MODIFY | Scoped module deliverable |

| `examples/a2ui_finance/finance_server.py` | MODIFY | Scoped module deliverable |

| `examples/agents/a2ui/linked_e2e/agent.py` | MODIFY | Scoped module deliverable |

| `examples/agents/a2ui/linked_e2e/seed_staging.py` | MODIFY | Scoped module deliverable |

| `examples/benchmarks/README.md` | MODIFY | Scoped module deliverable |

| `examples/benchmarks/agent_factory.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/tests/bots/database/test_database_agent.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `examples/a2ui/dashboard.py:24` — `SLUG = "polestar_graduates_directory"`; symbol `sym:examples/a2ui/dashboard.py#SLUG`.

- `examples/a2ui/server.py:31` — `logger = logging.getLogger("a2ui.example")`; symbol `sym:examples/a2ui/server.py#logger`.

- `examples/a2ui_finance/finance_dashboard.py:18` — `SNAPSHOTS_SLUG = "finance_projection_snapshots"`; symbol `sym:examples/a2ui_finance/finance_dashboard.py#SNAPSHOTS_SLUG`.

- `examples/a2ui_finance/finance_server.py:24` — `HERE = Path(__file__).resolve().parent`; symbol `sym:examples/a2ui_finance/finance_server.py#HERE`.

- `examples/agents/a2ui/linked_e2e/agent.py:43` — `class EpsonLinkedAgent(InfographicAuthoringMixin, Agent)`; symbol `sym:examples/agents/a2ui/linked_e2e/agent.py#EpsonLinkedAgent`.

- `examples/agents/a2ui/linked_e2e/seed_staging.py:30` — `logger = logging.getLogger("FEAT611.seed")`; symbol `sym:examples/agents/a2ui/linked_e2e/seed_staging.py#logger`.

- `examples/benchmarks/agent_factory.py:34` — `class _MockInventoryBot()`; symbol `sym:examples/benchmarks/agent_factory.py#_MockInventoryBot`.

- `packages/ai-parrot/tests/bots/database/test_database_agent.py:19` — `def test_database_agent_inherits_basicagent()`; symbol `sym:packages/ai-parrot/tests/bots/database/test_database_agent.py#test_database_agent_inherits_basicagent`.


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
      "path": "examples/a2ui/dashboard.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/a2ui/server.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/a2ui_finance/finance_dashboard.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/a2ui_finance/finance_server.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/agents/a2ui/linked_e2e/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/agents/a2ui/linked_e2e/seed_staging.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/benchmarks/README.md",
      "action": "MODIFY"
    },
    {
      "path": "examples/benchmarks/agent_factory.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/database/test_database_agent.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:examples/a2ui/dashboard.py#SLUG",
    "sym:examples/a2ui/server.py#logger",
    "sym:examples/a2ui_finance/finance_dashboard.py#SNAPSHOTS_SLUG",
    "sym:examples/a2ui_finance/finance_server.py#HERE",
    "sym:examples/agents/a2ui/linked_e2e/agent.py#EpsonLinkedAgent",
    "sym:examples/agents/a2ui/linked_e2e/seed_staging.py#logger",
    "sym:examples/benchmarks/agent_factory.py#_MockInventoryBot",
    "sym:packages/ai-parrot/tests/bots/database/test_database_agent.py#test_database_agent_inherits_basicagent"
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


### `examples/a2ui/dashboard.py` (MODIFY)


- `examples/a2ui/dashboard.py:141`; occurrences: 1; exact anchor:
```text
    toolkit = QuerysourceToolkit(programs=["polestar"])
```
Constructor sites verified at lines 141. Inspect multiline arguments at every site.

```python
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `examples/a2ui/server.py` (MODIFY)


- `examples/a2ui/server.py:59`; occurrences: 1; exact anchor:
```text
        toolkit = QuerysourceToolkit(programs=["polestar"])
```
Constructor sites verified at lines 59. Inspect multiline arguments at every site.

```python
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `examples/a2ui_finance/finance_dashboard.py` (MODIFY)


- `examples/a2ui_finance/finance_dashboard.py:125`; occurrences: 1; exact anchor:
```text
    toolkit = QuerysourceToolkit(programs=[PROGRAM])
```
Constructor sites verified at lines 125. Inspect multiline arguments at every site.

```python
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `examples/a2ui_finance/finance_server.py` (MODIFY)


- `examples/a2ui_finance/finance_server.py:56`; occurrences: 1; exact anchor:
```text
        toolkit = QuerysourceToolkit(programs=[PROGRAM])
```
Constructor sites verified at lines 56. Inspect multiline arguments at every site.

```python
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `examples/agents/a2ui/linked_e2e/agent.py` (MODIFY)


- `examples/agents/a2ui/linked_e2e/agent.py:116`; occurrences: 1; exact anchor:
```text
            *QuerysourceToolkit().get_tools(),
```
Constructor sites verified at lines 116. Inspect multiline arguments at every site.

```python
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `examples/agents/a2ui/linked_e2e/seed_staging.py` (MODIFY)


- `examples/agents/a2ui/linked_e2e/seed_staging.py:141`; occurrences: 1; exact anchor:
```text
    tk = QuerysourceToolkit(include_sql=True)  # allow_write=False: describe is a catalog read
```
Constructor sites verified at lines 141, 186, 213. Inspect multiline arguments at every site.

```python
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `examples/benchmarks/README.md` (MODIFY)


- `examples/benchmarks/README.md:126`; occurrences: 1; exact anchor:
```text
    toolkit = PostgresToolkit(dsn="postgresql://unused")  # never opened
```
Constructor sites verified at lines 126. Inspect multiline arguments at every site.

```markdown
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `examples/benchmarks/agent_factory.py` (MODIFY)


- `examples/benchmarks/agent_factory.py:102`; occurrences: 1; exact anchor:
```text
#         toolkit = PostgresToolkit(dsn="postgresql://unused")  # DSN never opened
```
Constructor sites verified at lines 102. Inspect multiline arguments at every site.

```python
# FILL IN: add the explicit constructor keyword data_catalog={} to the shown example.
# Explain provisioning CatalogEntry rows and configuring connection_env before running.
# Preserve existing example flags, imports, tenant choices and all unrelated content.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/bots/database/test_database_agent.py` (MODIFY)


- `packages/ai-parrot/tests/bots/database/test_database_agent.py:14`; occurrences: 1; exact anchor:
```text

# ---------------------------------------------------------------------------
# Static / class-level checks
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


- [ ] `examples/a2ui/dashboard.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `examples/a2ui/server.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `examples/a2ui_finance/finance_dashboard.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `examples/a2ui_finance/finance_server.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `examples/agents/a2ui/linked_e2e/agent.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `examples/agents/a2ui/linked_e2e/seed_staging.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `examples/benchmarks/README.md` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `examples/benchmarks/agent_factory.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/bots/database/test_database_agent.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 47: every listed example passes data_catalog explicitly; Python examples compile without executing external I/O.

- [ ] Examples describe catalog setup and default denial; no hidden automatic trusted exemption.

- [ ] Preserve example assets and unrelated prose; README changes only the relevant constructor/setup guidance.


## Validation Commands


- `pytest packages/ai-parrot/tests/bots/database/test_database_agent.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note


Pending implementation; the finalizer owns this section.
