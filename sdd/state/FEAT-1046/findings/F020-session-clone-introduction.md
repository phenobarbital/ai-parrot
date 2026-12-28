---
id: F020
query_id: Q044
type: git_log
intent: "History of session-clone introduction (create_session_clone, _bind_session_datasets; 1f628441e8)."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FG-005]
parent_id: null
depth: 0
---

# F020 — create_session_clone / _bind_session_datasets: introduced by agenttalk-dataset-context-profiles, not by 1f628441e8

## Summary

Pickaxe on origin/dev: `_bind_session_datasets` appears in exactly one commit, `bb16d6210e` (2026-12-04, "isolate dataset contexts in tools, REPL, PBAC and sessions"), in `packages/ai-parrot-server/src/parrot/handlers/agent.py`. `create_session_clone` is much older: the string is already in `pythonpandas.py` and `handlers/agent.py` at the monorepo migration (2026-03-23); its count in `pythonpandas.py` changed again in `dce2ce32cc` (2026-12-04, "request-local session REPL and fail-closed dataset policy"), and `5afc5acd70` (2026-12-16, TASK-6524) added a use in `bots/data.py`. The lead `1f628441e8` (2026-12-15) touches neither `pythonpandas.py` nor `handlers/agent.py`; it changes `bots/data.py` (+13) and `tools/manager.py` (+26) plus statistical tools, and is not a pickaxe hit for either symbol.

## Citations

- sha: `bb16d6210e` | 2026-12-04 | Jesus Lara | fix(agenttalk-dataset-context-profiles): isolate dataset contexts in tools, REPL, PBAC and sessions
  files (pickaxe `_bind_session_datasets`): `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  files (pickaxe `create_session_clone`): `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py`

- sha: `dce2ce32cc` | 2026-12-04 | Jesus Lara | fix(agenttalk-dataset-context-profiles): request-local session REPL and fail-closed dataset policy
  files: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`, `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py`

- sha: `5afc5acd70` | 2026-12-16 | Jesus Lara | feat(shared-catalog-dataset-snapshots): TASK-6524 — bind scoped agents and pin direct and streamed operations
  files: `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`

- sha: `bc195f2e7c` | 2026-12-02 | Jesus Lara | fix(executors-policy-fixes): TASK-5859 — Policy routing review follow-ups — fail-safe fallback, session paths, dispatch-bound binding
  files: `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py`

- sha: `5828bdf98c` | 2026-12-01 | Jesus Lara | fix(TASK-5832): serialize HTTP tool scopes through request completion
  files: `packages/ai-parrot-server/tests/handlers/test_agent_uploads.py`

- sha: `6036f275e6` | 2026-09-03 | Jesus Lara | feat(pythonrepl): execution_mode='inprocess' escape hatch + worker bootstrap diagnostics
  files: `packages/ai-parrot/tests/repl_worker/test_inprocess.py`

- sha: `d6a836e40b` | 2026-07-28 | Jesus Lara | feat(sandbox-hardening): TASK-1944 — port .locals/.globals call sites to namespace API
  files: `packages/ai-parrot/tests/repl_worker/test_callsites.py`

- sha: `dd7e0666ec` | 2026-05-30 | Jesus Lara | fixes over skill registry and pandas agent + infographic
  files: `packages/ai-parrot/tests/test_pythonpandas_integration.py`

- sha: `24007c1666` | 2026-03-23 | Jesus Lara | migrated from pipelines to parrot-pipelines
  files: `packages/ai-parrot-tools/src/parrot_tools/pythonpandas.py`, `packages/ai-parrot/src/parrot/tools/pythonpandas.py`

- sha: `4953611047` | 2026-03-23 | Jesus Lara | feat(monorepo-migration): TASK-398 — Workspace Scaffolding
  files: `packages/ai-parrot/src/parrot/handlers/agent.py`, `packages/ai-parrot/src/parrot/tools/pythonpandas.py`

- sha: `1f628441e82bd3822ea9f0e8331e991850057551` | 2026-12-15 | Jesus Lara | fix(analytics): bind session datasets and validate statistical inference (no body)
  files: 14 files, +1570/-544: `packages/ai-parrot/src/parrot/bots/data.py` (+13), `packages/ai-parrot/src/parrot/tools/manager.py` (+26), `packages/ai-parrot-tools/src/parrot_tools/_analysis_data.py` (+70, new), `correlationanalysis.py`, `regression_analysis.py`, `statistical_tests.py`, `breakeven.py`, `montecarlo.py`, `sensitivity_analysis.py` (parrot_tools), tests `packages/ai-parrot/tests/bots/test_pandasagent_statistical_tools.py`, `packages/ai-parrot/tests/tools/test_toolmanager_registration_hooks.py`, and `sdd/proposals/statistical-tools-pending.md`

## Notes

- Pickaxe reports commits where the occurrence count of the string changed in a file under `packages/`; it does not show what changed. "Why" is taken from subjects only: the per-request clone exists to isolate dataset contexts and permissions per request (slug `agenttalk-dataset-context-profiles`), which is the property the proposal says must be kept.
- `1f628441e8` binds session datasets for the analysis tools (through `bots/data.py` and ToolManager registration hooks); it is context for who else depends on the bound clone, not the origin of the clone.
- The timeline 2026-12-04 (request-local REPL clone) then 3.0.2 explains why production shows one clone and one private pool per request.
- [cross-lane: type=read, intent=read _bind_session_datasets in ai-parrot-server handlers/agent.py and create_session_clone in pythonpandas.py for the ExitStack scope and clone identity]
- [cross-lane: type=wiki, intent=find the spec or brief for agenttalk-dataset-context-profiles and shared-catalog-dataset-snapshots (FEAT ids, isolation requirements)]
