# TASK-6734: Void the old decision when an attempt is held again

**Feature**: FEAT-1074 — Restart-safe native recovery and reviewed handoff routing
**Spec**: `sdd/specs/sdd-coder-engine-fixes-8.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6730
**Assigned-to**: unassigned
**Discovered-from**: `issue:34acc928a2ab`

## Context

Spec §3 Module 6. After a verified transfer the hold is released and `SddCoderEngine._resolve_owned` drops the attempt from `_recovery_meta`. If `coder_merge` then runs on that same attempt and fails, `_settle_unaccepted` no longer finds the metadata, so it calls `_hold_attempt` and captures again. `RecoveryStore.hold` writes a fresh record but leaves `decision.json`, `review.json`, `transfer.json` and `seeded.json` of the earlier review in place.

The attempt then has no exit. An identical resolution replays the old receipt and `transfer()` returns the prior verified record before it reaches `_release_locked`; a different resolution is `recovery_conflict`; and `_require_no_pending_recovery` blocks every new attempt of the task. Observed on FEAT-1069 TASK-6709, attempt 1e8808bcd64b448ebb61c8a05d62290b.

## Scope

- When `hold()` takes a hold for an attempt that already has a durable `decision.json`, start a new review: carry the old revision forward so the next capture bumps it, set `returned_digest` to the old payload digest, write the hold (commit point), then void the old receipts with `_void_after_commit_sync`. This is the protocol `return_to_review` already uses.
- Archive `seeded.json` as `seeded-<payload_digest>.json` whenever a receipt is voided. Left in place, it marks the new decision as already spent and `pending_seed` never offers it. Do the same where `_resolve_sync` finishes an interrupted return.
- When `transfer()` replays a verified transfer whose hold is still held, release the hold before returning. This frees holds that are already stuck on disk with an unchanged snapshot, and completes a transfer interrupted between publishing and release.

**NOT in scope**: changes to `engine.py`; rebuilding `coder_merge` attempts from the durable hold after a restart (the in-memory attempt registry, also behind `issue:fcc2dacb12d0`); attempt-number budget; holds already stuck on disk whose recaptured snapshot differs from the decided one.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | Void on re-hold, archive the seeded marker, release on replay |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | Regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Everything needed is already imported in `recovery.py`: `asyncio`, `contextlib`, `os`, `Path`, `Dict`, `Any`, `Optional`. No dependencies added.

### Existing Signatures to Use

Lines verified at cf028c192c; TASK-6730 also edits this file, so re-locate every anchor first.

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:309` — `RecoveryStore.hold(self, attempt_uid, *, task_id, branch, path, execution_id="", meta=None) -> None`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:357` — `RecoveryStore._release_locked(self, attempt_uid)` (async; caller holds the attempt lock; never raises on a write error, the hold stays held)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:710` — `RecoveryStore._note_snapshot` sets `revision = int(record.get("revision", 0)) + 1` and keeps the other keys of the hold
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:974` — `RecoveryStore._resolve_sync`; its `returned_digest` branch unlinks a leftover `decision.json`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1090` — `RecoveryStore.transfer`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1214` — `RecoveryStore._void_after_commit_sync(self, attempt_uid, directory, receipt, code, cause)` (logs an `OSError`, never raises)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1228` — `RecoveryStore._void_receipt_sync(directory, receipt, code, cause)` (static)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1483` — `RecoveryStore._unspent_receipt(self, directory)` treats any `seeded.json` as spent
- `SddCoderEngine._settle_unaccepted` (`engine.py:4170`) and `SddCoderEngine._resolve_owned` (`engine.py:4696`) — the trigger; read only

### Does NOT Exist

- ~~a `withdraw` or `reopen` operation on `RecoveryStore`~~ — the FEAT-1050 decision against a general withdraw marker stands
- ~~a history of holds~~ — `hold.json` is overwritten; only the voided receipts are archived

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
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.hold",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.transfer",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._resolve_sync",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._void_receipt_sync"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Archive the seeded marker in the shared voiding step, because both callers need it.
2. Void on re-hold in `hold()`.
3. Release on replay in `transfer()`.
4. Add the tests.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`

```python
# In `_void_receipt_sync`, BEFORE its `for stale in ("decision.json", "review.json"):` loop (the text occurs 2 times
# in the file; the other one is in `_fail_transfer_sync` and stays as it is)
        # A later decision of this attempt must not look spent because an earlier one was seeded.
        with contextlib.suppress(FileNotFoundError):
            os.replace(directory / "seeded.json", directory / f"seeded-{payload_digest}.json")
```

```python
# In `_resolve_sync`, inside `if stored.get("payload_digest") == returned:`, BEFORE the
# `with contextlib.suppress(OSError):` that unlinks decision.json (occurrences of that unlink: 1)
                with contextlib.suppress(FileNotFoundError):
                    os.replace(attempt_dir / "seeded.json", attempt_dir / f"seeded-{returned}.json")
```

```python
# In `hold`, REPLACE the body of `async with self.lock_for(attempt_uid):`
            receipt: Optional[Dict[str, Any]] = None
            if self.root is not None:
                directory = self._attempt_dir(attempt_uid)
                receipt = await asyncio.to_thread(self._read_json, directory / "decision.json")
                if receipt:
                    # FILL IN: read the previous hold.json; set record["revision"] to the higher of its revision and
                    # the receipt's, and record["returned_digest"] to the receipt's payload_digest — AC-1, AC-2
                    ...
                try:
                    await asyncio.to_thread(self._write_hold_sync, attempt_uid, record)  # commit point
                except OSError as exc:
                    raise RecoveryCaptureError(f"cannot persist hold for {attempt_uid}: {exc}") from exc
                if receipt:
                    # FILL IN: await asyncio.to_thread(self._void_after_commit_sync, ...) with code
                    # "recovery_reheld" and a cause saying the attempt was held again after its decision — AC-1
                    ...
            self._held[attempt_uid] = record
```

```python
# In `transfer`, REPLACE `return prior  # replay of a completed transfer` (occurrences: 1)
                # The candidate is verified, so a hold that is still held (interrupted release, or taken again over
                # the same snapshot by an older engine) has nothing left to protect.
                await self._release_locked(attempt_uid)
                return prior  # replay of a completed transfer
```

**Why**: the hold is written before the receipts are voided so that a crash in between leaves a reviewable attempt whose `returned_digest` lets `_resolve_sync` finish the job. The revision must move, otherwise an unchanged snapshot would give the same digest and revision and the old resolution would still be accepted. A hold without a `decision.json` must be written exactly as today.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`

Insert before `async def test_return_to_review_survives_a_failed_receipt_void` (occurrences: 1). Reuse the store helpers of `test_return_to_review_reopens_an_unspent_handoff` and the sandbox set-up of `test_changed_task_contract_returns_the_handoff_to_review`.

### FILL IN checklist

- [ ] Revision and `returned_digest` in `hold()`
- [ ] Voiding call in `hold()`
- [ ] Tests for AC-1 to AC-6

## Acceptance Criteria

- [ ] AC-1: hold, capture, adopt and transfer an attempt, then hold and capture it again with unchanged content: it is pending with a higher revision, the old receipt is archived as `returned-<digest>.json`, the old resolution is refused as stale, and a fresh report plus a new decision transfers and releases the hold.
- [ ] AC-2: the same works when the content changed between the two captures, and when the first decision was `discard`.
- [ ] AC-3: when the first handoff had been seeded, the new decision is offered by `pending_seed` and can be seeded once.
- [ ] AC-4: a failure while voiding, after the hold is written, leaves the attempt reviewable by a new `RecoveryStore` on the same root, and the next resolution finishes the voiding, seeded marker included.
- [ ] AC-5: with `hold.json` set back to `held` on disk beside a matching verified transfer, replaying the identical resolution releases the hold and returns the same transfer without rewriting the candidate.
- [ ] AC-6: engine level: after an adopted and transferred attempt, a `merge` of that same attempt that fails validation leaves a hold the owner can review and resolve, after which the task can be dispatched again.
- [ ] A first hold, with no earlier decision, writes the same record as before; foreign owners are still refused without mutation.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Agent Instructions

Re-locate the anchors after TASK-6730. Do not edit `engine.py`; if AC-6 cannot pass without it, stop and record why in the Completion Note.

## Completion Note


- Task: TASK-6734
- Feature: sdd-coder-engine-fixes-8
- Implementation SHA: 07b586dd43118edfc7e0ae2647e77f9e6e668f30
- Closed at (UTC): 2026-12-21T23:39:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 725s · Tokens: n/a |

### Review fixes (feature review)
- 4b4ef18260: re-hold keeps the seat label and refuses another execution. The seat loss predates this task, so no model feedback was filed.
