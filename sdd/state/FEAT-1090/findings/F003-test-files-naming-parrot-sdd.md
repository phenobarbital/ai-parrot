---
id: F003
query_id: Q012
type: grep
intent: "Every test file that names parrot.sdd, by directory (packages/*/tests and root tests/)."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-003]
---

# F003 — Test files that name parrot.sdd, by directory

## Summary

93 test files name `parrot.sdd` (334 matching lines). All packaged hits are under `packages/ai-parrot/tests`; no other `packages/*/tests` tree matches. 59 files are in `packages/ai-parrot/tests/sdd`; the remaining 34 are spread over core test directories (flows 13, knowledge 6, experts 1, launcher 1, memory 1, self_ 1) and the root `tests/sdd` (2) and `tests/sdd_scripts` (9) trees.

| Directory | Files | Matching lines |
|---|---|---|
| `packages/ai-parrot/tests/experts` | 1 | 1 |
| `packages/ai-parrot/tests/flows` | 13 | 47 |
| `packages/ai-parrot/tests/knowledge` | 6 | 17 |
| `packages/ai-parrot/tests/launcher` | 1 | 1 |
| `packages/ai-parrot/tests/memory` | 1 | 1 |
| `packages/ai-parrot/tests/sdd` | 59 | 238 |
| `packages/ai-parrot/tests/self_` | 1 | 7 |
| `tests/sdd` | 2 | 4 |
| `tests/sdd_scripts` | 9 | 18 |

## Citations

- path: `packages/ai-parrot/tests/experts/test_expert_stages_docs.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_flow/test_subagent_defs.py`
  lines: n/a (files-only query; 2 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checkpoint.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_handoff_contract.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_codex_review_exception.py`
  lines: n/a (files-only query; 6 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_dispatcher.py`
  lines: n/a (files-only query; 2 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_lazy_exports.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py`
  lines: n/a (files-only query; 18 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_techwiki.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_shell_prefix_live.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py`
  lines: n/a (files-only query; 2 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py`
  lines: n/a (files-only query; 10 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/knowledge/wiki/procedure/test_index_plane.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/knowledge/wiki/procedure/test_resolver.py`
  lines: n/a (files-only query; 2 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py`
  lines: n/a (files-only query; 2 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py`
  lines: n/a (files-only query; 7 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py`
  lines: n/a (files-only query; 2 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/knowledge/wiki/test_welcome.py`
  lines: n/a (files-only query; 3 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/launcher/test_launcher_sdd_hook.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/memory/agent_memory/test_documentation.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/self_/test_doctor_sdd.py`
  lines: n/a (files-only query; 7 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd/test_close_task_ledger.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd/test_launch_worker.py`
  lines: n/a (files-only query; 3 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_brief_meta.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_check_asset_sync.py`
  lines: n/a (files-only query; 5 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_install_hooks.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_migrate_index.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_python_free_snippets.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_sdd_meta_config_defaults.py`
  lines: n/a (files-only query; 3 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_sync_process_exclusions.py`
  lines: n/a (files-only query; 1 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_worktree_push_protection.py`
  lines: n/a (files-only query; 3 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `tests/sdd_scripts/test_worktree_sync.py`
  lines: n/a (files-only query; 2 matching line(s))
  symbol: test module naming `parrot.sdd`

- path: `packages/ai-parrot/tests/sdd`
  lines: n/a
  symbol: 59 matching files (list omitted per query instructions); highest line counts: `test_installer.py` (21), `test_scripts_ledger_worktree.py` (21), `test_sdd_launch.py` (15), `test_techwiki_bundle.py` (13), `test_no_repo_script_refs.py` (12), `test_procedure_cli.py` (9), `test_sdd_cli.py` (8), `test_techwiki_api.py` (8)

## Notes

- The pattern is the dotted name only; tests that reach SDD through `parrot sdd ...` CLI calls, the root `scripts/sdd` shims, or a filesystem path are not counted here (see FC-004 for path-based hits, FC-012 for the root test trees).
- The root trees contain more files than match: `tests/sdd` has 7 test files (2 match), `tests/sdd_scripts` has 84 (9 match).
- Whether the 22 core-directory tests outside `tests/sdd` import SDD at module level or only patch/assert on its names was not inspected.
