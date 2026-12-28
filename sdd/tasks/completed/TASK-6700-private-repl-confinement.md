# TASK-6700: Confine private REPL worker filesystem

**Feature**: FEAT-1066 — REPL I/O gate and filesystem confinement
**Spec**: `sdd/specs/security-python-sanitizer-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b07c7571b417`

## Context

Implement M2: private worker confinement in the feature spec, for the linked major vulnerability reports. Claim actor: `agent:sdd-fix:bbabc821`.

## Scope

**Ladder**: R6 · reuses existing mechanisms in spec §3 (M2: private worker confinement)

Private workers use fail-closed filesystem confinement, separate writable output directories and retain chart export and data injection. Confirm FEAT-1065 integrated before marking the vulnerability resolved.

Implement only this module and listed tests. Related modules have separate tasks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | Wire private output directory and existing Landlock worker config |
| `packages/ai-parrot/tests/repl_worker/test_e2e.py` | MODIFY | Private worker and clone integration regressions |

## Codebase Contract (Anti-Hallucination)

`packages/ai-parrot/src/parrot/tools/pythonrepl.py`: `_acquire_worker_pool(self) -> "WorkerPool"` (:1021), `_get_worker_handle(self)` (:1120); `_worker_pool` initially None and `_session_id` is unique. `from parrot.tools.repl_worker import WorkerPool` is already used lazily. `WorkerConfig.model_copy` is used by `registry._effective` to set fs_isolation and chdir_to_output; `worker.serve` restricts before ready. `PythonPandasTool.create_session_clone` in `packages/ai-parrot/src/parrot/tools/pythonpandas.py`:259 allocates its own session ID and copies config. `worker_read_paths` and `restrict_filesystem` exist at `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py`:125,166. No private pool isolation currently enabled; no new OS sandbox implementation needed.

`packages/ai-parrot/tests/repl_worker/test_e2e.py` imports `WorkerPool`, `pytest`, and uses `repl_output_dir` fixture (conftest sets static_dir for child). Test `test_e2e_data_analysis_session` (:28) verifies export_chart and Arrow behavior.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/pythonrepl.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/repl_worker/test_e2e.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._acquire_worker_pool",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._get_worker_handle"
  ]
}
```

## Implementation Blueprint

1. In `packages/ai-parrot/src/parrot/tools/pythonrepl.py`, anchor `self._worker_pool = WorkerPool(` (one occurrence). Allocate exclusive private output directory beneath `self.static_dir / "reports" / "repl_sessions"` for the private pool, preserving instance identity; create with owner-only permissions and refuse failures. Use `self._worker_config.model_copy(update={"fs_isolation": True, "chdir_to_output": True})`. Pass the actual directory to the pool and ensure host output path discovery matches it. Keep registry leases and explicit inprocess path separate. Reuse existing pool to avoid changing directory mid-session. Verify artifact consumers and preserve chart export.
2. In `packages/ai-parrot/tests/repl_worker/test_e2e.py`, anchor `async def test_e2e_data_analysis_session(` (one occurrence). Add real private tool/clone worker tests for sibling sentinel read/write/rename denial via a trusted setup-code probe (so success establishes OS boundary beyond the AST gate), own-directory export, Arrow injection, unique paths, and no fallback when Landlock fails. Use pytest Landlock availability skip only for tests that actually require it; separately test failure behavior. Close pools/tools in finally. Integrate FEAT-1065 before feature closeout; do not edit its files. The explicit synchronous/in-process escape hatch is trusted and still uses the AST gate.

### Fill in checklist

- [ ] Verify each anchor and signature against current worktree.
- [ ] Apply all listed edits and focused regression tests.
- [ ] Run validation and inspect actual side effects / response evidence.

## Acceptance Criteria

- [ ] Spec AC2–AC3: Private workers use fail-closed filesystem confinement, separate writable output directories and retain chart export and data injection. Confirm FEAT-1065 integrated before marking the vulnerability resolved.
- [ ] Focused regression tests pass without unrelated behavior changes.

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_e2e.py -q`

## Completion Note

- Task: TASK-6700
- Feature: security-python-sanitizer-fixes-2
- Implementation SHA: 40bcf1a75b79bcc178ca8fafb4207a046f445d80
- Closed at (UTC): 2026-12-20T16:00:38+00:00
- Fix commits: 823ece504624d3dfe4e39a53e5d192f571b459c2

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 813s · Tokens: 154528 total · feedback coder-feedback:b26b305338cd90dff768336b |
