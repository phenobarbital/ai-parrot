# TASK-7019: Require a "native agent stopped" confirmation before capturing an adopted hold

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-7018
**Assigned-to**: unassigned
**Discovered-from**: `issue:8f060db85cb5`

## Context

After an engine restart nothing reports whether a native agent is still running. `begin_execution`
re-adopts its hold and marks it *uncaptured* (`self._uncaptured_adopted`). The first
`coder_recovery_report` (or `coder_resolve_recovery`) on such a hold calls `_capture_adopted`, which
snapshots the sub-worktree, or releases the hold when it is empty. A native agent that is still running
would be snapshotted mid-write, or lose its hold before it wrote anything.

Spec Module 10 (owner decision taken by default, spec §8): the owner must say explicitly that the native
agent has stopped. Without that statement the engine neither captures nor releases.

## Scope

**Ladder**: R6 · reuses `_capture_adopted` (`engine.py:5705`) · est. 20 LOC

- `SddCoderEngine._recovery_target` and `recovery_report` gain `native_stopped: bool = False`.
- `CoderRecoveryReportArgs` gains `native_stopped: bool = False`; `SddCoderToolkit.coder_recovery_report`
  forwards it and documents it.
- `resolve_recovery` passes nothing, so it is refused on an uncaptured adopted hold.

**NOT in scope**: `_capture_adopted`, `_capture_or_release`, `begin_execution`, detecting a live native
agent automatically, any agent prompt file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | gate in `_recovery_target`; argument on `recovery_report` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `CoderRecoveryReportArgs.native_stopped` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | forward and document the argument |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | new test; `_read_pages` helper |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new import in any file.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1217` — `self._uncaptured_adopted: Set[str]` (attempt uids adopted by `begin_execution` after a restart whose hold has no `snapshot_digest`; filled at line 1305).
- `engine.py:5705` — `async def _capture_adopted(self, attempt_uid: str) -> bool:` (captures, or releases an empty hold; `False` when released).
- `engine.py:5761` — `async def _recovery_target(self, feature: str, worktree: str, task_id: str, execution_id: str, attempt_uid: str) -> Tuple[_FeatureCtx, Callable[[str], str], Dict[str, Any]]:`; the block to gate:
  ```python
  meta = self._recovery_meta.get(attempt_uid, {})
  if attempt_uid in self._uncaptured_adopted and meta.get("execution_id") == execution_id:
      if not await self._capture_adopted(attempt_uid):
          raise CoderFailure("recovery_scope_mismatch", ...)
  ```
  Callers: `recovery_report` (line 5809) and `_resolve_owned` (`_ctx, classify, _context = await self._recovery_target(ctx.feature, ctx.worktree, task_id, execution_id, attempt_uid)`).
- `engine.py:5809` — `async def recovery_report(self, feature: str, worktree: str, task_id: str, execution_id: str, attempt_uid: str, cursor: Optional[str] = None) -> Dict[str, Any]:`
- `engine.py:231` — `CoderFailure(code, message, **details)`; the code `recovery_review_required` already exists (used by `_require_no_pending_recovery`).
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:954` — `class CoderRecoveryReportArgs(CoderPrepareNativeArgs)`: `attempt_uid: str = Field(..., pattern=ATTEMPT_UID_PATTERN)`, `cursor: Optional[str] = Field(default=None, max_length=256)`.
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:542` — `async def coder_recovery_report(self, feature: str, worktree: str, task_id: str, execution_id: str, attempt_uid: str, cursor: str | None = None) -> CoderResult:`; it calls `self._engine.recovery_report(feature, worktree, task_id, execution_id, attempt_uid, cursor)` (line 554).
- Tests (`test_delivery_recovery.py`): `EXEC_ID` (line 619), `async def _read_pages(engine, worktree, task) -> tuple` (line 622) — pages through `engine.recovery_report(...)`; `_native_engine(base_path, noop_probe)`; model test `test_begin_execution_captures_uncaptured_adopted_native_hold` (line 871).

### Does NOT Exist

- A `CoderFailure` code `native_not_stopped` / `native_still_running` — reuse `recovery_review_required`.
- `resolve_recovery(..., native_stopped=)` / `CoderResolveRecoveryArgs.native_stopped` — the confirmation is given on the report only.
- `self._native_alive()` or any process probe of the native agent — the engine cannot observe it; that is the defect.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._recovery_target",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.recovery_report",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._capture_adopted",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderRecoveryReportArgs",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_recovery_report"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# 1. _recovery_target signature: add a last parameter
        self, feature: str, worktree: str, task_id: str, execution_id: str, attempt_uid: str,
        native_stopped: bool = False,
# 2. anchor: `        if attempt_uid in self._uncaptured_adopted and meta.get("execution_id") == execution_id:`
#    (verified: engine.py:5775, occurrences: 1). Insert as the FIRST statement inside that `if`:
            if not native_stopped:
                raise CoderFailure(
                    "recovery_review_required",
                    f"attempt {attempt_uid} was adopted after an engine restart and is not captured yet; the engine "
                    "cannot tell whether its native agent is still running. Confirm that the agent has stopped, then "
                    "call coder_recovery_report with native_stopped=true",
                    attempt_uid=attempt_uid,
                )
# 3. recovery_report: add `native_stopped: bool = False` after `cursor`, pass it on:
        _ctx, classify, context = await self._recovery_target(
            feature, worktree, task_id, execution_id, attempt_uid, native_stopped
        )
#    and add to its docstring Raises: ``recovery_review_required`` for an uncaptured restart-adopted hold
#    without ``native_stopped``.
# 4. _resolve_owned is NOT changed: its call keeps the default, so a resolution on an uncaptured adopted hold
#    is refused until a report with the confirmation captured it.
```

**Why**: once a report with the confirmation captured the hold, `_capture_adopted` removes the uid from
`_uncaptured_adopted`; every later page and the resolution then pass the gate without the flag.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`

```python
# class CoderRecoveryReportArgs — add after `cursor`:
    native_stopped: bool = False
    """Owner's statement that the native agent of a restart-adopted attempt no longer runs (needed once, for an uncaptured hold)."""
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py`

```python
# anchor: `            self._engine.recovery_report(feature, worktree, task_id, execution_id, attempt_uid, cursor),`
# (verified: toolkit.py:554, occurrences: 1)
# 1. add the parameter `native_stopped: bool = False` after `cursor: str | None = None` in coder_recovery_report
# 2. pass it: self._engine.recovery_report(feature, worktree, task_id, execution_id, attempt_uid, cursor, native_stopped),
# 3. append to the tool docstring (it is the LLM-facing description):
#        An attempt adopted after an engine restart is captured only when `native_stopped=true`: pass it after
#        confirming that the attempt's native agent no longer runs. Without it the call answers
#        `recovery_review_required` and changes nothing.
```

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`

```python
# 1. `_read_pages` (line 622): add the keyword so existing restart tests keep stating the confirmation:
        last = await engine.recovery_report(
            "demo", str(worktree), task.task_id, EXEC_ID, task.attempt_uid, cursor, native_stopped=True
        )

# 2. New test after test_begin_execution_captures_uncaptured_adopted_native_hold:
async def test_recovery_report_requires_native_stopped(git_sandbox_feature: tuple, noop_probe: RosterProbe) -> None:
    """FEAT-1107 AC14: an uncaptured adopted hold is neither captured nor released without the owner's statement."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _native_engine(base_path, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", EXEC_ID)
    Path(prep.worktree_path, "pkg/t1.py").write_text("# in progress\n")

    restarted = _native_engine(base_path, noop_probe)
    await restarted.begin_execution("demo", str(worktree), EXEC_ID)

    with pytest.raises(CoderFailure) as raised:
        await restarted.recovery_report("demo", str(worktree), prep.task_id, EXEC_ID, prep.attempt_uid)
    assert raised.value.code == "recovery_review_required"
    assert "native_stopped" in raised.value.message
    record = (await restarted._recovery.inventory())[prep.attempt_uid]
    assert record["state"] == "held" and not record["snapshot_digest"]
    assert prep.attempt_uid in restarted._uncaptured_adopted

    items, _last = await _read_pages(restarted, worktree, prep)  # states native_stopped=True
    assert {item["path"] for item in items} == {"pkg/t1.py"}
    assert (await restarted._recovery.inventory())[prep.attempt_uid]["snapshot_digest"]
```

### Steps (in order)

1. Engine, model, toolkit edits. 2. `_read_pages` and the new test. 3. Run the Validation Commands and fix
   any other test **in `test_delivery_recovery.py`** that resolves or reports an uncaptured adopted hold
   directly: it must first report with `native_stopped=True`.

### FILL IN checklist

- [ ] A `resolve_recovery` refusal assertion (AC14, last clause): add to the new test, before the confirmed
  report, a `pytest.raises(CoderFailure)` around a `restarted.resolve_recovery(...)` call with a valid
  `RecoveryResolution` built like the `_decision(...)` helper does; expected code `recovery_review_required`.
  If building a valid resolution without a report is not possible (it needs the report's `report_ref`), assert
  the refusal through `restarted._recovery_target("demo", str(worktree), prep.task_id, EXEC_ID, prep.attempt_uid)`
  instead — bounded by AC14.
- [ ] If a test outside the four listed files fails because it reports an adopted hold, do not edit it: record
  it in the Completion Note (none is expected: the other callers report holds captured by the same engine).

## Acceptance Criteria

Covers: AC14

- [ ] `recovery_report` on an uncaptured restart-adopted hold raises `recovery_review_required` and leaves the hold held and uncaptured.
- [ ] With `native_stopped=True` the report captures and returns the files as before.
- [ ] `resolve_recovery` (through `_recovery_target` without the flag) is refused the same way.
- [ ] `coder_recovery_report` exposes and documents `native_stopped`; `ruff check` is clean on the three source files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_recovery_report_requires_native_stopped` | `test_delivery_recovery.py` | refusal, hold untouched, capture with the flag |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the four listed files. Never edit a file under
`.claude/`, `.agents/` or `.codex/` (the worker prompt is updated by a host session).

## Completion Note

*(filled at close)*
