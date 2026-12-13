---
id: FG-001
query_id: Q025, Q028
type: git_log
intent: "DatasetManager and auth guards recent activity (collisions, in-flight refactors)."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FG-001
---

# FG-001 — DatasetManager and `parrot/auth` were both changed in the last week; all of it is merged

## Summary

`tools/dataset_manager` had 14 commits on `origin/dev` in 45 days, in three bursts: FEAT-880 semantic source
(2026-11-12, per-subject frame slots and `self_governed` sources), TASK-5818 / FEAT-966-era REPL governance
(2026-12-01) and FEAT-949 dataset contexts with its security follow-ups (2026-12-03/04: fail-closed dataset
policy, session catalog isolation). `parrot/auth` changed on 2026-12-05 (FEAT-975: `permission.py` +79 lines,
`session(authorized_identity=...)` and `identity_eval_context`) and 2026-12-04 (FEAT-969: `context.py`).
Every owning feature index reports `completed_at` set, so nothing here is in flight, but `tool.py` and
`permission.py` are fresh code: a data-catalog spec must re-read them, not rely on older findings.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  commit: `6e5ebc29a7` 2026-12-04 — fix(agenttalk-dataset-context-profiles): close the gaps the review found in the security fixes (+17; also `sources/composite.py` +15)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  commit: `bb16d6210e` 2026-12-04 — fix(agenttalk-dataset-context-profiles): isolate dataset contexts in tools, REPL, PBAC and sessions (+49/-1)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/composite.py`
  commit: `dce2ce32cc` 2026-12-04 — fix(agenttalk-dataset-context-profiles): request-local session REPL and fail-closed dataset policy (+14)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py`
  commit: `0842b903e9` 2026-12-03 — feat(agenttalk-dataset-context-profiles): TASK-5946 (config.py +25, tool.py +18) — the `contexts` field
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  commit: `3af1d904e1` 2026-12-01 — feat(pandas-agent-latency-and-dataset-router): TASK-5845 (+25/-1)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  commit: `5af9aa9197` 2026-12-01 — fix(dataset-manager): TASK-5818 exclude governed frames from shared REPL state (+48/-12)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  commit: `90f8465509` 2026-11-12 — feat(datasetmanager-semantic-source): TASK-5521 — `DatasetManager.add_semantic` (+86)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  commit: `f696ecb97b` 2026-11-12 — feat(datasetmanager-semantic-source): TASK-5518 — DatasetEntry per-subject frame slots (+96/-10)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py`
  commit: `fa567941ff` 2026-11-12 — feat(datasetmanager-semantic-source): TASK-5515 — DataSource `self_governed` flag and `current_owner` hook (+24)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  commit: `b396eccb4d` 2026-11-11 — fix(dataset-fetch-terminal-errors): classify fetch failures (+104/-1)
- path: `packages/ai-parrot/src/parrot/auth/permission.py`
  commit: `c42e144d31` 2026-12-05 — feat(agent-persist-turn-flag): TASK-6125 — `session(authorized_identity=...)` and `identity_eval_context` (+79/-11)
- path: `packages/ai-parrot/src/parrot/auth/context.py`
  commit: `08a71cdfeb` 2026-12-04 — feat(agenttalk-scoped-agent-instances): TASK-6083 — scope inputs and fresh registry instance (+4)
- path: `packages/ai-parrot/src/parrot/auth/session_identity.py`
  commit: `0f58d33516` 2026-12-02 — feat(hitl-interaction-actions-callbacks): TASK-5923 (+41/-1)
- path: `packages/ai-parrot/src/parrot/auth/oauth2/service.py`
  commit: `54ff1d3f5f` 2026-11-01 — feat(connections-msteams): TASK-5091 — Teams connections use `ConnectionAuthorizer` (+8/-106)

## Notes

- Owning features, all with `completed_at` set in `sdd/tasks/index/` (local `dev` checkout, 2026-12-08):
  FEAT-949 (8 done), FEAT-969 (5 done), FEAT-975 (4 done), FEAT-924 (1 done), FEAT-932 (1 done).
- No commit in 45 days touched `auth/dataset_guard.py`, `auth/dataplane_guard.py`, `auth/pbac.py`,
  `auth/rls_registry.py` or `auth/system_account.py` (none appear in the 20 most recent `parrot/auth` commits).
- The 2026-11-12 FEAT-880 commits introduce a second governance path inside DatasetManager
  (`self_governed` sources, per-subject frame slots); a catalog adapter must coexist with it.
- [cross-lane: type=read, intent=re-read `auth/permission.py` after c42e144d31 — `authorized_identity` / `identity_eval_context` may already be the request-less identity the session-less callers need]
- [cross-lane: type=read, intent=`tool.py` FEAT-880 `self_governed` / `current_owner` path — how it interacts with `AuthorizingDataSource`]
