# TASK-5896: Documentation — wiki/bots/graph-database-toolkit.md

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5881, TASK-5882, TASK-5883, TASK-5884, TASK-5885, TASK-5886, TASK-5887, TASK-5888, TASK-5889, TASK-5890, TASK-5891, TASK-5892, TASK-5893, TASK-5894, TASK-5895
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M9. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses Ejemplo pg `packages/ai-parrot/examples/database/postgres_agent.py:65`; gap N9 · est. 200 LOC (M9 total; shared module estimate, not repeated scope).
Original module row: | M9 Migration and Navigator | R7 | Ejemplo pg `packages/ai-parrot/examples/database/postgres_agent.py:65`; gap N9 | G4, AC19–AC21 | Migración host-only y agente demo | 200 |

- Create exactly the docs.pages page using sdd/templates/techwiki-page.md; reference implemented APIs with ref: links and working examples.
- Document installation, explicit build/manual refresh, identity/generation, metadata-only sampling policy, taxonomy/inference/communities, project/use/sample grants and the five tools.
- Explain budgets, supported SELECT subset, type/lineage denials, pg/BQ DDL differences, uncertain cancellation, migration backup/rollback and no implicit repair.
- Document real-schema synthetic Navigator tests, active/superuser rules, repeated slug clarification, explicit demo limits, and the separate operator-gated live check. Do not claim production validation or access grants.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5881: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py; TASK-5882: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py; TASK-5883: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py; TASK-5884: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py; TASK-5885: consume packages/ai-parrot/pyproject.toml, uv.lock; TASK-5886: consume packages/ai-parrot/src/parrot/security/sql_analysis.py, packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py; TASK-5887: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py, packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py; TASK-5888: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py; TASK-5889: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py; TASK-5890: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py; TASK-5891: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py, packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py; TASK-5892: consume packages/ai-parrot-tools/src/parrot_tools/graph_database.py; TASK-5893: consume packages/ai-parrot/src/parrot/bots/database/agent.py; TASK-5894: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py; TASK-5895: consume packages/ai-parrot/examples/database/navigator_graph_agent.py, packages/ai-parrot/examples/database/postgres_agent.py; Required docs task consumes every documented symbol/config/fixture delivered above; direct dependencies are intentional per sdd-task documentation rule.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/graph-database-toolkit.md` | CREATE | Single required technical wiki page from the repository template. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

No existing Python callable is modified by this task; the file anchors/templates/manifests in the blueprint are its verified contract.

### Does NOT Exist

- **N9 (M9)**: `rg -n '(migrate_schema_graph|mso_jobs|modules_groups)' packages/ai-parrot/examples/database packages/ai-parrot/tests/knowledge/wiki/schema packages/ai-parrot/tests/integration/knowledge/wiki` → sin coincidencias (exit 1). Backup SQLite existe en plataforma; falta mapping/migración de identidad y escenario Navigator verificable. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

### Verified behaviour after review fixes (binding; the page must match it, verify in source)

- Accepted SQL: one `SELECT` over schema-qualified scalar base tables; non-recursive CTEs, derived tables in FROM/JOIN, scalar subqueries only in the root projection. No predicate or ORDER BY subqueries, set operations, USING, NATURAL, comma/cross joins, LATERAL, UNNEST or set-returning functions. Only INNER/LEFT joins with ON backed by an eligible relation. Parameters are `:name` only.
- Columns used outside the root output need the `use` grant; arrays, enum/user-defined, json/jsonb, interval and inet columns are denied. `allowed_functions` uses engine-rendered names.
- `GraphDatabaseToolkit(runtime)` exposes `graphdb_search_tables`, `graphdb_describe_table`, `graphdb_plan_join`, `graphdb_validate_query`, `graphdb_execute_query`; execution always revalidates.
- `DatabaseAgent(graph_runtime=...)` excludes `toolkits`/`schema_plane`, forwards only an allowlist of `ask()` options (see `_GRAPH_ASK_OPTIONS`), disables vector context, and passes caller context as escaped untrusted text. A closed agent cannot be reconfigured.
- Retrieval filters by grants before caps and may return `empty` with `truncated`; stored descriptions appear only when the caller can project every column involved.
- `migrate_schema_graph` is host-only, needs an existing catalog, an exact mapping of unowned legacy origins and a new backup path; migrated origins reject legacy writes and need an explicit build.
- Demos: `python -m examples.database.navigator_graph_agent <module-slug>` with `NAVIGATOR_GRAPH_CONFIG` (read both example headers). Exit 0 when unconfigured, 1 on a configured failure. There is no simulated-client demo mode; say so.
- CI runs the real-PostgreSQL connector contracts with `GRAPH_DATABASE_TEST_PG_DSN` and `GRAPH_DATABASE_REQUIRE_PG`; without them those cases skip. They were not run locally.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/bots/graph-database-toolkit.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

- Async I/O, Google-style docstrings and type hints. Use private helpers for implementation details; do not invent a public registry, base class or tool.
- No provider SDK LLM calls, no modification of clients/base.py, no regex fallback for SQL authorization. Errors/logs must not include secrets or sampled/query values.
- Model validation and tests are part of each slice. Blueprint gaps are planning notation only: final code must contain no FILL IN/NotImplementedError stubs.
- In a worktree activate the shared main-checkout venv and set PYTHONPATH to changed package src roots; never uv sync the shared environment. Save validation logs in artifacts/logs/.
- Existing regression test files listed by commands are read-only unless explicitly in this task table. New test files are declared outputs, not available during planning.

## Implementation Blueprint

### Steps (in order)

1. Create exactly the docs.pages page using sdd/templates/techwiki-page.md; reference implemented APIs with ref: links and working examples. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Document installation, explicit build/manual refresh, identity/generation, metadata-only sampling policy, taxonomy/inference/communities, project/use/sample grants and the five tools. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Explain budgets, supported SELECT subset, type/lineage denials, pg/BQ DDL differences, uncertain cancellation, migration backup/rollback and no implicit repair. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Document real-schema synthetic Navigator tests, active/superuser rules, repeated slug clarification, explicit demo limits, and the separate operator-gated live check. Do not claim production validation or access grants. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `wiki/bots/graph-database-toolkit.md` (CREATE)

```markdown
---
title: Graph Database Toolkit
summary: Discover SQL tables and evidenced joins, then validate and execute governed read queries.
---
# Graph Database Toolkit
## Purpose
FILL IN: scope and boundaries from approved spec §1/§2.
## Public API
FILL IN: ref links for the implemented models, store, adapters, enrichment, retrieval, services and facade.
## Configuration & Parameters
FILL IN: exact host configuration and fail-closed rights; no credential values.
## Usage Examples
FILL IN: runnable build/refresh/query/migration examples using the delivered APIs.
## Gotchas
FILL IN: drift, unsupported SQL, cancellation, sample provenance and live-test limits.
## Related
FILL IN: actual existing pages and API references, not invented links.
```

**Why this shape**: Single required technical wiki page from the repository template. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `wiki/bots/graph-database-toolkit.md` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Create exactly the docs.pages page using sdd/templates/techwiki-page.md; reference implemented APIs with ref: links and working examples.
- [ ] Document installation, explicit build/manual refresh, identity/generation, metadata-only sampling policy, taxonomy/inference/communities, project/use/sample grants and the five tools.
- [ ] Explain budgets, supported SELECT subset, type/lineage denials, pg/BQ DDL differences, uncertain cancellation, migration backup/rollback and no implicit repair.
- [ ] Document real-schema synthetic Navigator tests, active/superuser rules, repeated slug clarification, explicit demo limits, and the separate operator-gated live check. Do not claim production validation or access grants.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/graph-databasetoolkit.spec.md --root .`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5896`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5896
- Feature: graph-databasetoolkit
- Implementation SHA: 42991927a54249f44cd5b37615d16c000e19a33e
- Closed at (UTC): 2026-12-03T17:55:59+00:00
- Fix commits: 42991927a54249f44cd5b37615d16c000e19a33e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 137.088s · Tokens: 1950639/4666 |
