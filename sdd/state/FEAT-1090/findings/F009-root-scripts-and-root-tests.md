---
id: F009
query_id: Q021
type: glob
intent: "Root-level scripts/sdd shims and root tests that follow the package."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 300
parent_id: null
depth: 0
lane_ids: [FC-012]
---

# F009 — Root-level scripts/sdd shims and root SDD test trees

## Summary

Listing (non-recursive, `__pycache__` omitted; hidden dotfiles such as the baselines CI reads are not shown by `ls`): `scripts/sdd` holds 44 entries (5 .sh, 39 .py), `tests/sdd` holds 7 test files, and `tests/sdd_scripts` holds 85 entries (84 test files plus `__init__.py`). Many root script names equal packaged module names under `parrot.sdd.scripts` seen in other findings (`ensure_worktree`, `reserve_ids`, `sdd_meta`, `select_tests`, `finalize_task`, `check_task_graph`, `check_e2e_closeout`, `migrate_index`, `id_ledger`, `review_checkpoint`, `worktree_status`, `lint_new`…); whether each root file is a thin shim or an independent implementation was not read. Only 11 of the 91 root test files name `parrot.sdd` (FC-003); 8 name the `src/parrot/sdd` path (FC-004).

## Citations

- path: `scripts/sdd`
  lines: n/a
  symbol: 44 entries
  excerpt: |
    agy_hook.sh
    backfill_taxonomy.py
    brief_meta.py
    cache_test_contract.py
    calibrate_rlimit_as.py
    check_asset_sync.py
    check_e2e_closeout.py
    check_id_collisions.py
    check_ledger_snapshot.py
    check_spec_consequences.py
    check_task_graph.py
    check_task_state.py
    closeout_builtins.py
    closeout_hooks_config.py
    close_resolved_issues.py
    close_task.sh
    codex_hook.sh
    doc_taxonomy.py
    ensure_worktree.py
    finalize_task.py
    heal_orphans.sh
    id_ledger.py
    __init__.py
    insight.py
    install_hooks.py
    launch_worker.sh
    lint_new.py
    migrate_index.py
    nightly_red_set.py
    price_coverage.py
    profile_execution.py
    prune_intake.py
    regen_core_paths.py
    reserve_ids.py
    review_checkpoint.py
    run_closeout_hooks.py
    sdd_meta.py
    select_tests.py
    spec_tools.py
    tag_yaml_fixtures.py
    test_report.py
    token_audit.py
    verify_antigravity_coder_live.py
    worktree_status.py

- path: `tests/sdd`
  lines: n/a
  symbol: 7 entries
  excerpt: |
    test_close_task_ledger.py
    test_codex_sdd_sync.py
    test_e2e_exploration_write_guard.py
    test_launch_worker.py
    test_ledger_lifecycle_acceptance.py
    test_ledger_workflow_twins.py
    test_sdd_fix_docs.py

- path: `tests/sdd_scripts`
  lines: n/a
  symbol: 85 entries
  excerpt: |
    __init__.py
    test_backfill_taxonomy.py
    test_brainstorm_intake_contract.py
    test_brief_meta.py
    test_brief_scaffold_integration.py
    test_brief_template_contract.py
    test_cache_test_contract.py
    test_check_asset_sync.py
    test_check_e2e_closeout.py
    test_check_id_collisions.py
    test_check_ledger_snapshot.py
    test_check_spec_consequences.py
    test_check_task_graph.py
    test_check_task_state.py
    test_ci_run_policy.py
    test_closeout_builtins.py
    test_closeout_hooks_config.py
    test_close_resolved_issues.py
    test_command_contracts.py
    test_command_twin_parity.py
    test_contract_probe_hosts.py
    test_contract_validation.py
    test_decision_audit_entry_points.py
    test_design_research_templates.py
    test_doc_taxonomy.py
    test_e2e_ci_plans.py
    test_e2e_closeout_contract.py
    test_e2e_spec_contract.py
    test_e2e_teardown_hook.py
    test_ensure_worktree.py
    test_feat581_plan.py
    test_feat699_budget_doc.py
    test_feat699_doc_contract.py
    test_feat709_doc_contract.py
    test_feat722_doc_contract.py
    test_feat801_doc_contract.py
    test_git_parrot_flow.py
    test_id_ledger.py
    test_insight_sdd.py
    test_install_hooks.py
    test_intake_docs.py
    test_intake_procedure.py
    test_intake_templates.py
    test_lint_new.py
    test_migrate_index.py
    test_native_artifact_declaration.py
    test_necessity_ladder_contract.py
    test_nightly_red_set.py
    test_nightly_tests_workflow.py
    test_no_type_hotfix_refs.py
    test_price_coverage.py
    test_proposal_parallel.py
    test_pr_policy_wording_contract.py
    test_prune_intake.py
    test_python_free_snippets.py
    test_replay_complexity_policy.py
    test_repo_runner_config.py
    test_reserve_ids.py
    test_run_closeout_hooks.py
    test_sdd_brief_command_contract.py
    test_sdd_brief_twin_contract.py
    test_sdd_done_brief_contract.py
    test_sdd_done_hooks_contract.py
    test_sdd_installer_ci_job.py
    test_sdd_meta_branch_policy.py
    test_sdd_meta_config_defaults.py
    test_sdd_meta.py
    test_sdd_meta_resolve_flow.py
    test_sdd_spec_hotfix_removed_contract.py
    test_sdd_spec_intake_contract.py
    test_sdd_taxonomy.py
    test_sdd_worker_brief_contract.py
    test_select_tests.py
    test_spec_tools.py
    test_spec_validation_contract_template.py
    test_sync_process_exclusions.py
    test_tag_yaml_fixtures.py
    test_techwiki_closeout_contract.py
    test_techwiki_workflow_contract.py
    test_template_taxonomy.py
    test_test_report.py
    test_worktree_plan.py
    test_worktree_push_protection.py
    test_worktree_status.py
    test_worktree_sync.py

## Notes

- CI invokes root scripts as modules and files: `python -m scripts.sdd.check_id_collisions`, `scripts.sdd.check_task_state`, `scripts.sdd.check_ledger_snapshot`, `python scripts/sdd/check_asset_sync.py`, `python scripts/sdd/nightly_red_set.py`, with baselines `scripts/sdd/.collision_baseline.json` and `scripts/sdd/.task_state_baseline.json` (FC-010).
- Root scripts with hard-coded `packages/ai-parrot` paths: `agy_hook.sh`, `close_task.sh`, `heal_orphans.sh`, `launch_worker.sh`, `check_asset_sync.py`, `regen_core_paths.py` (FC-011). Core's `test_scope/guard.py` names `scripts/sdd/select_tests.py` in an argv (FC-011).
- Root test files whose names indicate they pin workflow/CI/doc contracts rather than module code: `test_sdd_installer_ci_job.py`, `test_ci_run_policy.py`, `test_nightly_tests_workflow.py`, `test_techwiki_workflow_contract.py`, `test_command_twin_parity.py`, `test_check_asset_sync.py`, `test_python_free_snippets.py`.
- The file lists are longer than the 10-line excerpt guideline because the template asks a glob finding for the full file list.
- [cross-lane: type=git_log, intent=Whether scripts/sdd/*.py became shims over parrot.sdd.scripts in FEAT-633 or remain independent copies]
