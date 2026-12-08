# TASK-6241: Documentation — data catalog, QuerySource, MCP-local, dataset contexts

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: medium

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6218, TASK-6219, TASK-6220, TASK-6221, TASK-6222, TASK-6223, TASK-6224, TASK-6225, TASK-6226, TASK-6227, TASK-6228, TASK-6229, TASK-6230, TASK-6231, TASK-6232, TASK-6233, TASK-6239

**Assigned-to**: unassigned


## Context


Implement spec module(s) M13 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `wiki/tools/querysource-toolkit.md`, `wiki/tools/mcp-local-toolkits.md`, `policies/datasets/` · est. 0 LOC — M13: documentation and sample policy

Create/update exactly the four declared wiki pages using sdd/templates/techwiki-page.md. Document entry fields, clearance, tenancy/shadowing, REST, connection references, migration and the three reversed rules. Link the actual module-qualified APIs and sample policy; explain the FEAT-989 prerequisite and 30-second revocation window.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Documentation — data catalog, QuerySource, MCP-local, dataset contexts: TASK-6218: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/datacatalog/models.py, packages/ai-parrot/src/parrot/datacatalog/__init__.py; TASK-6219: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/datacatalog/caller.py; TASK-6220: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/datacatalog/store.py, packages/ai-parrot/src/parrot/datacatalog/pg.py; TASK-6221: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/datacatalog/catalog.py; TASK-6222: document implemented interfaces/configuration in packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py; TASK-6223: document implemented interfaces/configuration in packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py, packages/ai-parrot-tools/src/parrot_tools/querysource/config.py, packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml; TASK-6224: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/bots/database/toolkits/base.py, packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py; TASK-6225: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py, packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py, packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py, packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py; TASK-6226: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py; TASK-6227: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py, packages/ai-parrot/src/parrot/tools/dataset_manager/config.py; TASK-6228: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/datacatalog/refresh.py; TASK-6229: document implemented interfaces/configuration in packages/ai-parrot-server/src/parrot/server/migrations/providers.py, packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql, packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.check.sql; TASK-6230: document implemented interfaces/configuration in packages/ai-parrot-server/src/parrot/handlers/datacatalog.py, packages/ai-parrot-server/src/parrot/manager/manager.py; TASK-6231: document implemented interfaces/configuration in packages/ai-parrot-server/src/parrot/handlers/user_objects.py; TASK-6232: document implemented interfaces/configuration in packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py, packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py, packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py, packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py, packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py; TASK-6233: document implemented interfaces/configuration in packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py; TASK-6239: document implemented interfaces/configuration in policies/datasets/catalog-clearance.yaml.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `wiki/tools/data-catalog.md` | CREATE | Scoped module deliverable |

| `wiki/tools/querysource-toolkit.md` | MODIFY | Scoped module deliverable |

| `wiki/tools/mcp-local-toolkits.md` | MODIFY | Scoped module deliverable |

| `wiki/tools/dataset-context-profiles.md` | MODIFY | Scoped module deliverable |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


No Python imports are added by these documentation/configuration edits.


### Existing Signatures to Use


No existing Python symbols are consumed; retain the verified file anchors below.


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
      "path": "wiki/tools/data-catalog.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/tools/querysource-toolkit.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/tools/mcp-local-toolkits.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/tools/dataset-context-profiles.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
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


### `wiki/tools/data-catalog.md` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```markdown
---
title: Data Catalog
summary: Curated datasets with per-call tenant and confidentiality authorization.
---
# Data Catalog
## Purpose
<!-- FILL IN: the grant ∩ effective tenants ∩ clearance ∩ active access rule. -->
## Public API
- [`DataCatalog`](ref:parrot.datacatalog.catalog.DataCatalog)
- [`CatalogEntry`](ref:parrot.datacatalog.models.CatalogEntry)
- [`CallerScope`](ref:parrot.datacatalog.caller.CallerScope)
## Configuration & Parameters
<!-- FILL IN: grants, connection_env, TTL, default clearance, sample roles and REST routes. -->
## Usage Examples
<!-- FILL IN: complete in-memory catalog and REST provisioning examples without secrets. -->
## Gotchas
<!-- FILL IN: hard-cut migration, three reversed rules, shadowing, tenant prefixes and code-only sentinel. -->
## Related
- [QuerySource Toolkit](querysource-toolkit.md)
- [MCP-local Toolkits](mcp-local-toolkits.md)
- [Dataset Context Profiles](dataset-context-profiles.md)
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `wiki/tools/querysource-toolkit.md` (MODIFY)


- `wiki/tools/querysource-toolkit.md:27`; occurrences: 1; exact anchor:
```text
toolkit = QuerysourceToolkit()
```

```markdown
<!-- Update the existing page in place; preserve frontmatter and all unrelated sections. -->
## Data catalog authorization
<!-- FILL IN: page-specific configuration, migration behavior, copyable examples and links. -->
<!-- Record the relevant reversed rule and link data-catalog.md for the full access model. -->
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `wiki/tools/mcp-local-toolkits.md` (MODIFY)


- `wiki/tools/mcp-local-toolkits.md:5`; occurrences: 1; exact anchor:
```text
# Expose Toolkits as Local MCP (`parrot mcp-local`)
```

```markdown
<!-- Update the existing page in place; preserve frontmatter and all unrelated sections. -->
## Data catalog authorization
<!-- FILL IN: page-specific configuration, migration behavior, copyable examples and links. -->
<!-- Record the relevant reversed rule and link data-catalog.md for the full access model. -->
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `wiki/tools/dataset-context-profiles.md` (MODIFY)


- `wiki/tools/dataset-context-profiles.md:6`; occurrences: 1; exact anchor:
```text
# Dataset Context Profiles
```

```markdown
<!-- Update the existing page in place; preserve frontmatter and all unrelated sections. -->
## Data catalog authorization
<!-- FILL IN: page-specific configuration, migration behavior, copyable examples and links. -->
<!-- Record the relevant reversed rule and link data-catalog.md for the full access model. -->
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `wiki/tools/data-catalog.md` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `wiki/tools/querysource-toolkit.md` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `wiki/tools/mcp-local-toolkits.md` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `wiki/tools/dataset-context-profiles.md` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 48: all four pages validate; API links point to implemented symbols.

- [ ] Record FEAT-228 anonymous-public behavior, FEAT-558 programs=None hard cut and FEAT-535 multi-tenant catalog reads.

- [ ] Explain code-only TRUSTED_INTERNAL, no SQL migration bypass, and no secret-bearing configuration examples.


## Validation Commands


- `parrot sdd techwiki check --spec sdd/specs/data-catalog.spec.md --root .`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6241
- Feature: data-catalog
- Implementation SHA: 41d9da2b77c76bcdb1de0a06a3c18e3ad8bf5145
- Closed at (UTC): 2026-12-08T05:44:13+00:00
- Fix commits: 41d9da2b77c76bcdb1de0a06a3c18e3ad8bf5145

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 243.9s · feedback coder-feedback:fd92a7560ce25bd0cb37fd31 |
