# TASK-6594: One reviewed recovery handoff per task; list every pending attempt (deadlock fix)

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:fef87537cbce`

---

## Context

Spec §1 A, §2 M1 — the user's target issue. A same-seat repair leaves two held attempts for one task. The
reviewer learns about them one at a time, can record a non-discard decision for both, and then
`RecoveryStore.pending_seed` raises `recovery_stale` forever (no tool can change a stored decision). Observed in
BRIEF-experience-generations (execution da1da08e-…, attempts e7f4d364… and cf904baf…).

---

## Scope

**Ladder**: R6 · reuses `RecoveryStore._inventory_sync` / `owned_by` / `_read_json` (recovery.py:1257-1268) · est. 60 LOC

- Add `RecoveryStore._sibling_handoff_sync(attempt_uid, execution_id, record) -> str` and call it in `_resolve_sync`
  right after the replay return, for every non-discard decision: refuse with `recovery_conflict` naming the sibling.
- Make the `pending_seed` ambiguity error name both attempt uids (keep it fail-closed).
- Rewrite `SddCoderEngine._require_no_pending_recovery` to raise ONE error listing every pending attempt of the task
  (`attempt_uid=<first>`, `attempt_uids=[sorted]`).
- Append the sibling pending attempts to the `recovery_held` diagnostic (keep its current prefix text).
- Re-key `self._resolution_locks` by `(execution_id, task_id)` in `resolve_recovery` (type annotation at `engine.py:740`).
- Tests in `test_delivery_recovery.py`.

**NOT in scope**: AC5 rules / route / budget (TASK-6595); a withdraw marker (declined); any change to `decision.json` write-once semantics.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | sibling check in _resolve_sync; pending_seed message |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | _require_no_pending_recovery, recovery_held diagnostic, lock key |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | regression tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (code identical to `fa8b022ce9`). Use these exact names.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.recovery import RecoveryReviewError  # recovery.py (raised throughout)
# engine.py already imports asyncio; CoderFailure is defined at engine.py:185
```

### Existing Signatures to Use
```python
# recovery.py
class RecoveryStore:  # :229
    async def pending_attempts(self) -> Dict[str, str]  # :677 attempt_uid -> task_id (held, with snapshot)
    def _load_review_target(self, attempt_uid, execution_id)  # :699 -> (record, snapshot, directory)
    def _resolve_sync(self, attempt_uid: str, execution_id: str, res: RecoveryResolution,
                      classify: Callable[[str], str]) -> Tuple[RecoveryReceipt, bool]  # :904
        # prior = _existing()  :922  (2nd occurrence :983 is inside the FileExistsError handler)
    def pending_seed(self, execution_id: str, task_id: str, worktree: str) -> Optional[Dict[str, Any]]  # :1253
        # hold["state"] / self.owned_by(hold, execution_id) / hold.get("task_id") / hold["meta"]["feature_worktree"]  :1257-1264
        # skip: no decision.json, decision == "discard", or seeded.json exists  :1266-1268
        # raise RecoveryReviewError("recovery_stale", "ambiguous or unverifiable recovery handoff")  :1283
# engine.py
class CoderFailure(Exception):  # :185  __init__(self, code: str, message: str, **details: Any)
self._resolution_locks: Dict[str, asyncio.Lock] = {}  # :740
async def _require_no_pending_recovery(self, task_id: str) -> None  # :4055 (loop at :4061)
async def resolve_recovery(self, feature, worktree, task_id, execution_id, attempt_uid, resolution)  # lock at :4146
# _run_task_attempts recovery_held diagnostic  :5622
# toolkit.py:265  error=CoderError(code=exc.code, message=exc.message, details=exc.details)  -> details reach the caller
```

### Does NOT Exist
- ~~`RecoveryManager`~~ — the class is `RecoveryStore` (the issue text is wrong)
- ~~`RecoveryStore._sibling_handoff_sync`~~ — created by this task
- ~~a per-task lock in `RecoveryStore`~~ — serialization lives in the engine's `_resolution_locks`
- ~~`TaskResult.attempt_uids`~~ — not added; the diagnostic text and the error details carry the list

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._resolve_sync",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.pending_seed",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_no_pending_recovery",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.resolve_recovery",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.__init__"
  ]
}
```

---

## Implementation Notes

- The sibling check runs AFTER the replay return so a stored receipt keeps replaying
  (`test_review_resolution_replay_conflict_and_concurrency` must stay green).
- A sibling handoff is "live" when its `decision.json` exists, its decision is not `discard`, and `seeded.json` does not
  exist — the same skip rule `pending_seed` uses (recovery.py:1266-1268). A seeded handoff is spent, so a new decision is fine.
- `_resolve_sync` already runs in a worker thread (`resolve` uses `asyncio.to_thread`), so the extra inventory read does
  not block the event loop.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_sibling_handoff_sync` and call it in `_resolve_sync` — *why*: refuse the second handoff before anything is written.
2. Improve the `pending_seed` message — *why*: name the attempts if legacy state is ever ambiguous.
3. Rewrite `_require_no_pending_recovery` and the `recovery_held` suffix — *why*: the reviewer must see every attempt at once.
4. Re-key `_resolution_locks` — *why*: sibling attempts used different keys, so two checks could race.
5. Write the tests, run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)
```python
# occurrences: 2 for 'prior = _existing()' (verified: grep -c) -> disambiguate with the following lines:
#         prior = _existing()
#         if prior is not None:
#             return prior, False
#         revision = int(record.get("revision", 1))      (verified: recovery.py:922-925)
# INSERT between "return prior, False" and "revision = ...":
        if res.decision != "discard":
            sibling = self._sibling_handoff_sync(attempt_uid, execution_id, record)
            if sibling:
                raise RecoveryReviewError(
                    "recovery_conflict",
                    f"task {record.get('task_id', '')} already has a reviewed handoff in attempt {sibling}; at most one "
                    f"attempt per task may hand off work -- resolve attempt {attempt_uid} with decision=discard",
                )

    # new method, next to pending_seed:
    def _sibling_handoff_sync(self, attempt_uid: str, execution_id: str, record: Dict[str, Any]) -> str:
        """Return another attempt of the same task whose non-discard handoff is still unspent, else an empty string.

        FEAT-1050 (issue:fef87537cbce): a task may carry at most one reviewed handoff; a second one would make
        pending_seed ambiguous forever.
        """
        task_id = record.get("task_id")
        worktree = record.get("meta", {}).get("feature_worktree")
        for uid, hold in sorted(self._inventory_sync().items()):
            if uid == attempt_uid or not self.owned_by(hold, execution_id):
                continue
            if hold.get("task_id") != task_id or hold.get("meta", {}).get("feature_worktree") != worktree:
                continue
            directory = self._attempt_dir(uid)
            stored = self._read_json(directory / "decision.json")
            # FILL IN: return uid when stored is truthy, stored["decision"] != "discard" and not (directory / "seeded.json").exists()
        return ""
```
**Why**: placing the check after the replay return keeps replays working; checking `seeded.json` mirrors `pending_seed`.
FILL IN first: confirm `record` from `_load_review_target` is the hold dict with `task_id` and `meta.feature_worktree`
(read recovery.py:699); if it is not, read the hold via `self._inventory_sync()[attempt_uid]`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` — `pending_seed` message (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"ambiguous or unverifiable recovery handoff"' recovery.py) — line 1283
                raise RecoveryReviewError(
                    "recovery_stale",
                    # FILL IN: "ambiguous or unverifiable recovery handoff for <task_id>: attempt <uid>" plus
                    # " and attempt <found['uid']>" when found is not None — bounded by AC-3
                )
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'for other, other_task in sorted((await self._recovery.pending_attempts()).items()):' engine.py) — :4061
# REPLACE the loop of _require_no_pending_recovery with:
        pending = sorted(uid for uid, other_task in (await self._recovery.pending_attempts()).items() if other_task == task_id)
        if pending:
            raise CoderFailure(
                "recovery_review_required",
                f"{task_id} has unreviewed recovery work in attempt(s) {', '.join(pending)}; review every one with "
                "coder_recovery_report / coder_resolve_recovery before replacing them -- at most one may hand off "
                "work, discard the others",
                attempt_uid=pending[0],
                attempt_uids=pending,
            )

# occurrences: 1 (verified: grep -c 'async with self._resolution_locks.setdefault(attempt_uid, asyncio.Lock()):' engine.py) — :4146
        async with self._resolution_locks.setdefault((execution_id, task_id), asyncio.Lock()):
# and at :740:  self._resolution_locks: Dict[Tuple[str, str], asyncio.Lock] = {}

# occurrences: 1 (verified: grep -c 'recovery_held: attempt {rec.attempt_uid} left work that was retained for review' engine.py) — :5622
# FILL IN: before building the TaskResult, compute
#   siblings = sorted(u for u, t in (await self._recovery.pending_attempts()).items() if t == task.task_id and u != rec.attempt_uid)
# and append  f"; also pending review for {task.task_id}: {', '.join(siblings)} -- review all, at most one may hand off work"
# to the existing recovery_held text when siblings is non-empty — keep the existing prefix unchanged (tests match it).
```
**Why**: one error naming all attempts removes the one-at-a-time discovery that caused the deadlock.

### FILL IN checklist
- [ ] `_sibling_handoff_sync` live-handoff condition — bounded by AC-1 (same rule as pending_seed)
- [ ] `pending_seed` message — bounded by AC-3
- [ ] `recovery_held` sibling suffix — bounded by AC-2; existing prefix unchanged
- [ ] Tests — bounded by the Test Specification

---

## Acceptance Criteria

- [ ] AC-1 A second non-discard decision for a task whose sibling has an unspent non-discard handoff is refused with
      `recovery_conflict` naming the sibling; a `discard` is accepted; nothing is written for the refused decision.
- [ ] AC-2 `_require_no_pending_recovery` raises once with every pending uid (`details["attempt_uids"]`, sorted); the
      `recovery_held` diagnostic lists sibling pending attempts.
- [ ] AC-3 `pending_seed`'s ambiguity error names both attempts; replay tests stay green.
- [ ] AC-4 `_resolution_locks` is keyed by `(execution_id, task_id)`.
- [ ] AC-5 Validation Commands pass; `ruff check` clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py — reuse this file's helpers (_init_repo, _git, the capture/hold helpers used by
# test_resolution_replay_and_dispatch and test_review_resolution_replay_conflict_and_concurrency).

async def test_second_non_discard_handoff_for_task_is_refused(tmp_path):
    """Two held attempts of task T: A repair (transfer verified), then B repair -> recovery_conflict naming A;
    B discard -> accepted; pending_seed(OWNER, "T", wt) returns A. Fails on dev."""

async def test_pending_recovery_error_lists_every_attempt(tmp_path):
    """Two pending holds for T -> one CoderFailure recovery_review_required, details['attempt_uids'] == sorted both."""

async def test_recovery_held_diagnostic_names_sibling_attempts(tmp_path):
    """A task whose same-seat repair is red again -> the recovery_held line names both attempt uids."""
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


- Task: TASK-6594
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: 888b4c695714f5b90fa90e1aef39e7e2d97e274f
- Closed at (UTC): 2026-12-19T01:31:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 258s · Tokens: 3225065 in / 15834 out |
