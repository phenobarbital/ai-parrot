---
id: F021
query_id: Q045
type: git_log
intent: "Recent history of pythonrepl.py / pythonpandas.py."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FG-006]
parent_id: null
depth: 0
---

# F021 — pythonrepl.py / pythonpandas.py history, last 120 days

## Summary

12 commits on origin/dev since 2026-09-02 (Jesus Lara / "Jesus"). Themes: worker-pool bug fixes and the in-process escape hatch (September), executor auto-sizing hotfix (2026-11-11), manager-bound redaction and alias binding (FEAT-932, TASK-5856, TASK-5818, early December), the request-local session REPL of `agenttalk-dataset-context-profiles` (2026-12-04), and the `PYTHON_REPL_*` settings (2026-12-17). The log covers both files together; per-file attribution is only known where another finding gives it.

## Citations

- sha: `0df3794ff5` | 2026-12-17 | Jesus Lara | feat(conf): settings to cut the startup memory of an agent server
  files: `packages/ai-parrot/src/parrot/tools/pythonrepl.py` (see FG-003)

- sha: `dce2ce32cc` | 2026-12-04 | Jesus Lara | fix(agenttalk-dataset-context-profiles): request-local session REPL and fail-closed dataset policy
  files: `packages/ai-parrot/src/parrot/tools/pythonpandas.py` (see FG-005)

- sha: `bb16d6210e` | 2026-12-04 | Jesus Lara | fix(agenttalk-dataset-context-profiles): isolate dataset contexts in tools, REPL, PBAC and sessions

- sha: `bc195f2e7c` | 2026-12-02 | Jesus Lara | fix(executors-policy-fixes): TASK-5859 — Policy routing review follow-ups — fail-safe fallback, session paths, dispatch-bound binding

- sha: `1eb31cdf47` | 2026-12-02 | Jesus Lara | style(tools-abstract-tech-debt): FEAT-932 — full lint pass

- sha: `6e4b56e0f0` | 2026-12-02 | Jesus Lara | fix(tools-abstract-tech-debt): TASK-5856 — REPL redaction follows the dispatching manager

- sha: `087bdb2be1` | 2026-12-01 | Jesus Lara | fix(pandas): TASK-5818 preserve manager aliases during initial binding

- sha: `cda8a07e6f` | 2026-11-11 | Jesus | fix(repl-executor-default-size): HOTFIX-repl-executor-default-size-1 — auto-size PythonREPLTool executor

- sha: `106613f96a` | 2026-09-03 | Jesus Lara | feat(repl-worker-idle-detection-memory-guardrails): TASK-2778 — Add two-stage deadline interruption and in-process verdict

- sha: `6036f275e6` | 2026-09-03 | Jesus Lara | feat(pythonrepl): execution_mode='inprocess' escape hatch + worker bootstrap diagnostics

- sha: `e1fca304fa` | 2026-09-02 | Jesus | style: apply black formatting (post sdd-worker)

- sha: `78f6afbd09` | 2026-09-02 | Jesus | feat(bug-workerpool-repl): TASK-2761 — no blank errors on the REPL path

## Notes

- `cda8a07e6f` introduced the executor auto-size (`_effective_ceiling(cfg) + cfg.prewarm_pool_size`) that `0df3794ff5` rewired to `default_worker_config()`; a shared pool must revisit it, since the source says clones share the executor.
- `bc195f2e7c` ("session paths, dispatch-bound binding") and `6e4b56e0f0` (redaction follows the dispatching manager) show clone/manager binding was reworked three times in the two weeks before 3.0.2; isolation tests from those commits are the regression net for stage B.
- [cross-lane: type=read, intent=read _acquire_worker_pool and the executor sharing between a tool and its session clones in pythonrepl.py / pythonpandas.py]
