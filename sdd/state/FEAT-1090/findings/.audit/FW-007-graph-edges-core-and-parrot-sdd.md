---
id: FW-007
query_id: Q001
type: wiki_query
intent: "Follow-up: which typed `references` edges the knowledge graph holds between parrot/sdd and the rest of the repository (both directions)."
executed_at: 2026-12-27T13:52:35Z
duration_ms: 20013
parent_id: FW-001
depth: 1
---

# FW-007 — Graph `references` edges between `parrot/sdd` and the rest of core

## Summary

`wikitoolkit related` was run on the 67 Python file pages directly under `packages/ai-parrot/src/parrot/sdd/` and `packages/ai-parrot/src/parrot/sdd/scripts/` (the `techwiki/` and `_assets/` subdirectories were not enumerated). Incoming edges from non-test code outside `parrot/sdd`: 4 core modules (`parrot/conf.py`, `parrot/knowledge/wiki/ledger/sdd_meta.py`, `parrot/knowledge/wiki/ledger/integration.py` → `parrot/sdd/config.py`; `parrot/knowledge/wiki/procedure/index.py` → `parrot/sdd/scripts/procedure_sources.py`) and 26 repo-root `scripts/` shims → `parrot/sdd/scripts/__init__.py`. Outgoing edges: `parrot/sdd` references 33 core modules outside itself — `parrot/launcher.py`, `parrot/mcp/portability.py`, `parrot/experts/*`, `parrot/flows/dev_loop/*` (incl. `sdd_coder/*`) and `parrot/knowledge/wiki/{decisions,experience,ledger,procedure}/*`. The graph does not hold edges for function-local imports: `launcher.main_parrot`'s three deferred `parrot.sdd.scripts` imports (FW-003) are absent, so this edge list is a lower bound.

## Citations

### Incoming (core, non-test → parrot/sdd)

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: n/a (graph edge)
  symbol: references `parrot/sdd/config.py`
  excerpt: |
    ← [file:packages/ai-parrot/src/parrot/conf.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: n/a (graph edge)
  symbol: references `parrot/sdd/config.py`
  excerpt: |
    ← [file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: n/a (graph edge)
  symbol: references `parrot/sdd/config.py`
  excerpt: |
    ← [file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/index.py`
  lines: n/a (graph edge)
  symbol: references `parrot/sdd/scripts/procedure_sources.py`
  excerpt: |
    ← [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/index.py] (references)

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: n/a (graph edge target)
  symbol: target of 3 core modules
  excerpt: |
    ← [file:packages/ai-parrot/src/parrot/conf.py] (references)
    ← [file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py] (references)
    ← [file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py] (references)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/procedure_sources.py`
  lines: n/a (graph edge target)
  symbol: target of `parrot/knowledge/wiki/procedure/index.py`
  excerpt: |
    ← [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/index.py] (references)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/__init__.py`
  lines: n/a (graph edge target)
  symbol: target of 26 repo-root shims: remove_worktree.py, sdd/backfill_taxonomy.py, sdd/brief_meta.py, sdd/cache_test_contract.py, sdd/check_e2e_closeout.py, sdd/check_id_collisions.py, sdd/check_spec_consequences.py, sdd/check_task_graph.py, sdd/check_task_state.py, sdd/close_resolved_issues.py, sdd/closeout_builtins.py, sdd/closeout_hooks_config.py, sdd/doc_taxonomy.py, sdd/ensure_worktree.py, sdd/finalize_task.py, sdd/id_ledger.py, sdd/install_hooks.py, sdd/migrate_index.py, sdd/prune_intake.py, sdd/reserve_ids.py, sdd/review_checkpoint.py, sdd/run_closeout_hooks.py, sdd/select_tests.py, sdd/spec_tools.py, sdd/test_report.py, sdd/worktree_status.py
  excerpt: |
    ← [file:scripts/sdd/ensure_worktree.py] (references)
    ← [file:scripts/sdd/reserve_ids.py] (references)
    ← [file:scripts/remove_worktree.py] (references)

- path: `scripts/sdd/ensure_worktree.py`
  lines: n/a (graph edge)
  symbol: shim → `parrot/sdd/scripts/__init__.py` (one of the 26; all live under `scripts/sdd/` except `scripts/remove_worktree.py`)
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/sdd/scripts/__init__.py] (references)

- path: `scripts/remove_worktree.py`
  lines: n/a (graph edge)
  symbol: shim → `parrot/sdd/scripts/__init__.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/sdd/scripts/__init__.py] (references)

### Outgoing (parrot/sdd → core outside parrot/sdd)

- path: `packages/ai-parrot/src/parrot/experts/contributions.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `experts_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/experts/contributions.py] (references)

- path: `packages/ai-parrot/src/parrot/experts/grid/loader.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `experts_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/experts/grid/loader.py] (references)

- path: `packages/ai-parrot/src/parrot/experts/grid/models.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `experts_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/experts/grid/models.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/review_checkpoint.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/check_task_graph.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/review_checkpoint.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/review_checkpoint.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/check_task_graph.py`, `scripts/finalize_task.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/optimization_models.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/finalize_task.py`, `scripts/review_checkpoint.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/optimization_models.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/finalize_task.py`, `scripts/review_checkpoint.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py] (references)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/task_scheduler.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/review_checkpoint.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/flows/dev_loop/task_scheduler.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/consequences_render.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/check_spec_consequences.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/consequences_render.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/models.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/check_spec_consequences.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/models.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/render.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/check_spec_consequences.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/render.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/spec_audit.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/check_spec_consequences.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/spec_audit.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/spec_entries.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/check_spec_consequences.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/spec_entries.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/experience/fastpath.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_hook.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/experience/fastpath.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/experience/graduation.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/experience/graduation.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/experience/models.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/experience/models.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/experience/service.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/experience/service.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/experience/sync.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/experience/sync.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/experience/transitions.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_hook.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/experience/transitions.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/migrate_index.py`, `scripts/sdd_meta.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/index.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/procedure.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/index.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/models.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/procedure_probes.py`, `scripts/procedure.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/models.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/plane.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/procedure.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/plane.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/producers.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/procedure.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/producers.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/resolver.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/procedure.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/resolver.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/validate.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/procedure.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/procedure/validate.py] (references)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/project.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `scripts/experience_cli.py`, `scripts/procedure.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/knowledge/wiki/project.py] (references)

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `installer.py`, `cli.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/launcher.py] (references)

- path: `packages/ai-parrot/src/parrot/mcp/portability.py`
  lines: n/a (graph edge)
  symbol: referenced by `parrot/sdd/` → `installer.py`
  excerpt: |
    → [file:packages/ai-parrot/src/parrot/mcp/portability.py] (references)

### Tests that reference parrot/sdd modules (graph, incoming)

- path: `packages/ai-parrot/tests/sdd/`
  lines: n/a
  symbol: ~55 test modules (e.g. `test_installer.py`, `test_sdd_cli.py`, `test_sdd_cli_import_light.py`, `test_sdd_helpers_import_light.py`, `test_no_repo_script_refs.py`, `test_launcher_experience_fast_path.py`, `test_wheel_only_foreign_repo.py`, `conftest.py`)
  excerpt: |
    ← [file:packages/ai-parrot/tests/sdd/test_installer.py] (references)

- path: `tests/sdd_scripts/`
  lines: n/a
  symbol: root-level tests (`test_sdd_meta_config_defaults.py`, `test_sync_process_exclusions.py`, `test_worktree_sync.py`, `test_worktree_push_protection.py`, `test_python_free_snippets.py`, `test_brief_meta.py`)
  excerpt: |
    ← [file:tests/sdd_scripts/test_worktree_sync.py] (references)

- path: `packages/ai-parrot/tests/flows/dev_loop/`
  lines: n/a
  symbol: dev-loop tests referencing `parrot/sdd` modules (e.g. `test_worktree_environment.py#test_control_files_include_experience_hook`, wiki score=1.00 on a follow-up query)
  excerpt: |
    test_control_files_include_experience_hook — Deny worktree and installed copies of every experience hook control file.

- path: `packages/ai-parrot/tests/knowledge/wiki/`
  lines: n/a
  symbol: wiki tests referencing `parrot/sdd` modules
  excerpt: |
    ← [file:packages/ai-parrot/tests/knowledge/wiki/...] (references)

## Notes

- Shape recorded by the graph: the dependency is two-way. `parrot/sdd` depends on core subsystems (dev_loop, wiki ledger/experience/procedure/decisions, experts, launcher, mcp.portability), and core depends back on `parrot/sdd/config.py` from `parrot/conf.py` (a module the sdd_coder engine imports at top level, FW-002) and from two wiki-ledger modules, and on `parrot/sdd/scripts/procedure_sources.py` from the procedure index.
- Graph limits: edges are file-level `references`; no line numbers; deferred/function-local imports and string-built `-m parrot.sdd.scripts.X` commands are not edges. `parrot/cli.py` does not appear as an importer, although `parrot sdd` is mounted from it (lazy mount).
- Other-lane findings already in the directory cover part of this from code: `FC-101-sdd-config-public-names`, `FC-102-launcher-sdd-hook-fast-path`, `FC-103-cli-lazy-subcommand-table`, `FC-104-conf-module-level-worktree-root`.
- [cross-lane: type=grep, intent=exact import lines (file:line) for the 4 core→parrot.sdd edges: parrot/conf.py, knowledge/wiki/ledger/sdd_meta.py, knowledge/wiki/ledger/integration.py, knowledge/wiki/procedure/index.py]
- [cross-lane: type=grep, intent=all "parrot.sdd" occurrences under packages/*/src outside parrot/sdd, including deferred imports and subprocess argv strings, to complete this lower bound]
- [cross-lane: type=glob, intent=files under packages/ai-parrot/src/parrot/sdd/techwiki/ and _assets/ (not enumerated here) and their importers]
