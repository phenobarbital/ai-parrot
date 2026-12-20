# TASK-6596: Expose recovery metrics in delivery_report and gate record_feedback on the recovery cause

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6595
**Assigned-to**: unassigned
**Discovered-from**: `issue:a2ee0b8a04e4`

---

## Context

Spec §1 C, §2 M3. FEAT-1039 AC8 is dead code: `RecoveryStore.metrics()` (recovery.py:1521) has no caller in
`packages/*/src`. And `record_feedback` (engine.py:3029) records model feedback for any attributed attempt, even one
held with cause `invalid_contract` or `infrastructure` (`_recovery_cause`, engine.py:3523). Only a verified
implementation defect may drive model feedback.

---

## Scope

**Ladder**: R2 · reuses `RecoveryStore.metrics` (recovery.py:1521), `RecoveryStore.hold_record` (TASK-6595), the hold's
top-level `cause` that `_consolidate` writes through `annotate` (engine.py:3512-3516) · est. 35 LOC

- `delivery_report`: keep the inspection dict and add `"recovery_metrics": await self._recovery.metrics()`. Any
  `Exception` from `metrics()` is logged at warning and reported as `{"status": "unknown"}`, never raised.
- `RecoveryStore.hold_cause(attempt_uid) -> Optional[str]` (sync): the `cause` of `hold_record(attempt_uid)`;
  `None` when the attempt has no hold or no cause.
- `record_feedback`: right after the attribution check, a present cause other than `implementation_defect` raises
  `CoderFailure("feedback_ineligible", ...)`. No hold, or no cause: today's behaviour.
- `ERROR_CODES` gains `feedback_ineligible`.
- `toolkit.py`: the docstrings of `coder_delivery_report` and `coder_record_feedback` only. Tests in both test files.

**NOT in scope**: changing `_recovery_cause` or the `metrics()` shape; filtering metrics per execution; suspension
(unchanged, spec §2 M3); a gate on `record_review`; the worker guidance copies (TASK-6593, host-applied); recovery.py
hardening (TASK-6597).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `feedback_ineligible` in ERROR_CODES |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `RecoveryStore.hold_cause` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `recovery_metrics` in delivery_report; feedback gate |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | two tool docstrings only |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | metrics, gate and hold_cause tests |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` | MODIFY | ERROR_CODES test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (dev_loop code identical at `623f007075`). Line numbers are
> dev's; TASK-6594/6595 shift them, so locate every edit by its anchor. VERIFY anything not listed with `grep` or `read`.

### Verified Imports
```python
import asyncio  # engine.py:15 (already imported) — asyncio.to_thread for the sync hold_cause
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple  # recovery.py:33 (already imported)
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback, CoderFeedbackReceipt  # engine.py:37 (and CoderFeedbackStore)
# tests: from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback  (test_feedback.py:16 does the same)
```

### Existing Signatures to Use
```python
# engine.py
class CoderFailure(Exception):  # :185  __init__(self, code: str, message: str, **details: Any)
self._recovery = RecoveryStore(durable_root)  # :737, rebuilt with the evidence store at :743
async def delivery_report(self, feature: str, worktree: str, task_id: str, execution_id: str) -> Dict[str, Any]  # :1980
    return await inspection.delivery_report(...)  # :2018 inside try; except clauses :2024-2030
async def record_feedback(self, feature: str, worktree: str, feedback: CoderFeedback,
                          execution_id: Optional[str] = None) -> CoderFeedbackReceipt  # :3029
    if self._feedback_sources.get(feedback.attempt_uid) != expected:  # :3039 attribution check; raise ends :3042
await self._recovery.annotate(attempt_uid, cause=self._recovery_cause(result), ...)  # :3512-3516, when state != "empty"
@staticmethod
def _recovery_cause(result: TaskResult) -> str  # :3523 -> "implementation_defect" | "invalid_contract" | "infrastructure"
# recovery.py
self._held: Dict[str, Dict[str, Any]] = {}  # :244
async def hold(self, attempt_uid, *, task_id, branch, path, execution_id="", meta=None) -> None  # :260 (record has no "cause")
async def annotate(self, attempt_uid: str, **fields: str) -> None  # :1428; merges non-empty fields at the TOP level (:1436)
def hold_record(self, attempt_uid: str) -> Optional[Dict[str, Any]]  # TASK-6595: sync; _held, else hold.json; None if unknown
def _metrics_sync(self) -> Dict[str, Any]  # :1480
async def metrics(self) -> Dict[str, Any]  # :1521; keys: pending, unknown, selected, excluded, failed_transfers,
                                            # by=[{cause, decision, backend, model, count}], feedback_eligible (:1528)
# models.py
ERROR_CODES: frozenset[str] = frozenset(  # :51 ; "recovery_pending", at :117 ; TASK-6595 adds its two codes right after it
# toolkit.py
class SddCoderToolkit(AbstractToolkit):  # :84
async def coder_record_feedback(self, feature, worktree, feedback, execution_id: str) -> CoderResult  # :366 (docstring :369-379)
async def coder_delivery_report(self, feature, worktree, task_id, execution_id: str) -> CoderResult  # :459 (docstring :460-467)
```

### Does NOT Exist
- ~~`RecoveryStore.hold_cause`~~ — added by this task
- ~~`feedback_ineligible` in `ERROR_CODES`~~ — added by this task (`CoderError` rejects a code outside the closed set)
- ~~a `"recovery_metrics"` key in any delivery report~~ — added by this task
- `RecoveryStore.metrics_for(execution_id)`, an `async` `hold_cause` — not in the spec; do not invent them
- `hold["meta"]["cause"]` — the cause is a top-level key of the hold record, never inside `meta`
- a caller of `RecoveryStore.metrics()` under `packages/*/src` — none today

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#ERROR_CODES",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.delivery_report",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_feedback",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_delivery_report",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_record_feedback"
  ]
}
```

---

## Implementation Notes

- `hold_record` may read `hold.json` from disk, so `hold_cause` is sync and `record_feedback` calls it through
  `asyncio.to_thread` (never block the event loop).
- Only `_consolidate` writes a cause, and only for a non-empty unaccepted attempt. A merged attempt's hold has no cause, so
  its feedback is still recorded (the common case). With a durable root a released hold keeps its cause on disk.
- Gate order: `_resolve_feature` → attribution check → cause gate → `execution_id` binding → store. An unknown attempt
  is still `invalid_arguments`; a refused one writes nothing to the feedback store.
- `metrics()` is store-wide (every attempt under the durable root), not per execution. The spec fixes that; do not filter.
- `except Exception` does not catch `asyncio.CancelledError`; keep it that way.
- Run `test_feedback.py` once by hand (outside the Validation Contract): it records feedback on a held attempt with no cause.

---

## Implementation Blueprint

### Steps (in order)
1. Add `feedback_ineligible` to `ERROR_CODES` — *why*: `CoderError` is a closed set.
2. Add `RecoveryStore.hold_cause` — *why*: one read of the hold's cause, memory or disk.
3. Add `recovery_metrics` to `delivery_report` — *why*: AC8, the metrics were dead code.
4. Add the feedback gate to `record_feedback` — *why*: AC9.
5. Update the two toolkit docstrings — *why*: they are the LLM-facing tool descriptions.
6. Add the tests, run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)
```python
# occurrences: 0 on dev, 1 after TASK-6595 (verified: grep -c '"recovery_budget_exhausted",' models.py); TASK-6595 adds it
# right after '"recovery_pending",' (occurrences: 1, :117). AFTER it; if it is absent, AFTER '"recovery_pending",':
        # FEAT-1050 M3: coder_record_feedback for an attempt held with a recovery cause other than implementation_defect.
        "feedback_ineligible",
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _metrics_sync(self)' recovery.py) — :1480 ; new method goes BEFORE it
    def hold_cause(self, attempt_uid: str) -> Optional[str]:
        """Recovery cause recorded on *attempt_uid*'s hold; ``None`` without a hold or a cause (FEAT-1050 M3).

        Sync (``hold_record`` may read ``hold.json``): call it through ``asyncio.to_thread`` from async code.
        """
        record = self.hold_record(attempt_uid)
        cause = record.get("cause") if record else None
        return str(cause) if cause else None
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# delivery_report — occurrences: 1 (verified: grep -c 'return await inspection.delivery_report(' engine.py) — :2018
# REPLACES that line:
            report: Dict[str, Any] = await inspection.delivery_report(
# occurrences: 1 (verified: grep -c 'raise CoderFailure("branch_not_found", str(exc)) from exc' engine.py) — :2028
# AFTER the "except ValueError" clause that follows it (:2029-2030; its raise line has 2 occurrences, :1978 and :2030 —
# use the one right after the branch_not_found anchor), at method level, as the method's last statements:
        try:
            recovery_metrics: Dict[str, Any] = await self._recovery.metrics()
        except Exception:  # advisory: a metrics read failure never fails the delivery report
            self.logger.warning("recovery metrics unavailable for execution %s", execution_id, exc_info=True)
            recovery_metrics = {"status": "unknown"}
        report["recovery_metrics"] = recovery_metrics
        return report
# docstring — occurrences: 1 (verified: grep -c '`inspection.delivery_report` for its exact shape.' engine.py) — :1999
# AFTER it:
            Also carries ``recovery_metrics`` (``RecoveryStore.metrics()``), or ``{"status": "unknown"}`` when they
            cannot be read.

# record_feedback — occurrences: 1 (verified: grep -c 'feedback must match a known attempt' engine.py) — :3041
# AFTER the closing ")" of that raise (:3042), BEFORE "if execution_id is not None:" (:3043):
        cause = await asyncio.to_thread(self._recovery.hold_cause, feedback.attempt_uid)
        if cause is not None and cause != "implementation_defect":
            raise CoderFailure(
                "feedback_ineligible",
                f"attempt {feedback.attempt_uid} was held for recovery with cause {cause!r}; only an "
                "implementation_defect may drive model feedback",
                attempt_uid=feedback.attempt_uid,
                cause=cause,
            )
# docstring — occurrences: 1 (verified: grep -c 'feedback.execution_id` that conflicts with it) before recording.' engine.py)
# — :3035 ; AFTER it:

        FEAT-1050: refused with ``feedback_ineligible`` when the attempt's recovery hold carries a cause other than
        ``implementation_defect``; an attempt without a hold or a cause is recorded as before.
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` (MODIFY)
```python
# coder_delivery_report — occurrences: 1 (verified: grep -c 'never fabricated as a pass.' toolkit.py) — :466 ; AFTER it:
        The result also carries `recovery_metrics`: recovery receipt counts by cause,
        decision, backend and model, plus `pending`, `unknown` and `feedback_eligible`
        (`{"status": "unknown"}` when they cannot be read).
# coder_record_feedback — occurrences: 1 (verified: grep -c 'Records survive issue closure and cleanup.' toolkit.py) — :378
# AFTER it:
        Refused with `feedback_ineligible` when the attempt was held for recovery with a
        cause other than implementation_defect (an invalid contract or an infrastructure failure).
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'sdd_coder.recovery import RecoveryCaptureError' test_delivery_recovery.py) — :27 ; AFTER it:
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback
# APPEND at the end of the file (after the TASK-6594 / TASK-6595 tests):
# --------------------------------------------------------------------------- metrics + feedback gate (TASK-6596)
# FILL IN: the three tests of the Test Specification — bounded by AC-1, AC-2, AC-3
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_coder_result_error_codes_closed_set():' test_models.py) — :61
# AFTER that function (its body ends at :65):
def test_feedback_ineligible_is_a_known_error_code():
    """FEAT-1050 M3: the feedback gate's code is in the closed set."""
    assert "feedback_ineligible" in ERROR_CODES
    assert CoderError(code="feedback_ineligible", message="m").code == "feedback_ineligible"
```

### FILL IN checklist
- [ ] The three `test_delivery_recovery.py` tests — bounded by AC-1, AC-2, AC-3 and the recipe in the Test Specification

---

## Acceptance Criteria

- [ ] AC-1 `delivery_report` returns `recovery_metrics` with every `metrics()` key (`pending`, `unknown`, `selected`,
      `excluded`, `failed_transfers`, `by`, `feedback_eligible`); a `metrics()` failure gives `{"status": "unknown"}`,
      logged at warning, never raised.
- [ ] AC-2 `hold_cause` returns the hold's `cause` from memory or from `hold.json` after a restart, and `None` with no
      hold or no cause.
- [ ] AC-3 `record_feedback` raises `feedback_ineligible` (details `attempt_uid`, `cause`) for an attributed attempt whose
      hold cause is present and not `implementation_defect`; `implementation_defect`, no cause and no hold are recorded.
- [ ] AC-4 `feedback_ineligible` is in `ERROR_CODES`; the two toolkit docstrings name `recovery_metrics` and
      `feedback_ineligible`; nothing else in `toolkit.py` changes.
- [ ] AC-5 Validation Commands pass; `ruff check` clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`

---

## Test Specification

Native recipe (as `test_native_repair_seeds_fresh_worktree` does, test_delivery_recovery.py:1016): `SddCoderEngine(roster=RosterConfig(seats=
[RosterSeat(label="native", kind="native", model="haiku")]), probe=noop_probe, worktree_base_path=str(base_path))`,
`await engine.begin_execution("demo", str(worktree), EXEC_ID)`, `prep = await engine.prepare_native("demo",
str(worktree), "TASK-0001", EXEC_ID)`. `prepare_native` holds the attempt (no cause) and creates its branch. Build the
feedback with the fields of `test_feedback.feedback()` and `attempt_uid=prep.attempt_uid, backend="native",
model=prep.model`. Set a cause with `await engine._recovery.annotate(prep.attempt_uid, cause=...)`. For "no hold",
register `engine._feedback_sources["f" * 32] = engine._feedback_sources[prep.attempt_uid]` and use that uid. None is marked "fails on dev".

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
async def test_delivery_report_exposes_recovery_metrics(git_sandbox_feature, noop_probe, monkeypatch):
    """recovery_metrics has every metrics() key and feedback_eligible == 0; metrics() raising -> {"status": "unknown"}."""
async def test_feedback_refused_for_non_defect_recovery_cause(git_sandbox_feature, noop_probe):
    """Hold cause infrastructure -> feedback_ineligible; implementation_defect -> recorded; no hold -> recorded."""
async def test_hold_cause_reads_memory_then_durable_hold(tmp_path):
    """Not in spec §4: None without hold or cause; the annotated cause from memory and from hold.json after a restart."""
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
def test_feedback_ineligible_is_a_known_error_code():
    """Not in spec §4: the code is in ERROR_CODES and CoderError accepts it."""
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-tech-debt-2 --feature-id FEAT-1050`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/sdd-coder-engine-tech-debt-2.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close <TASK-ID> sdd-coder-engine-tech-debt-2 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6596
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: e003cee3b59d97b108eff6fee9ae25c235d52dde
- Closed at (UTC): 2026-12-19T01:49:31+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 202s · Tokens: 2329907 in / 10546 out |
