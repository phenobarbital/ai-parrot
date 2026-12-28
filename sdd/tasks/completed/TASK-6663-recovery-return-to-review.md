# TASK-6663: RecoveryStore.return_to_review and unspent_handoff_branches (lossless exit for a recorded handoff)

**Feature**: FEAT-1055 — sdd-coder engine fixes 7 (one dispatchability rule for reviewed recovery decisions)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-7.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6662
**Assigned-to**: unassigned
**Discovered-from**: `issue:b3136d2e63e1`
**Discovered-from**: `issue:d1cfabe8459b`

---

## Context

Spec §1 B and §2 M2 (rev 0.2). Both issues end with "the recorded decision cannot be changed (`recovery_conflict`),
so the task and its dependents stay blocked". Their concrete routes were fixed by `446e16489b`, but the dead end is
unchanged for any recorded `repair` / `redispatch` whose seats stop being dispatchable after the decision: `transfer`
(recovery.py:1081) already released the hold, `report` / `resolve` need a held attempt (`_load_review_target`,
recovery.py:759), a different decision is refused (`recovery_conflict`, recovery.py:986-989), and the unspent seed
blocks every fresh attempt. This task adds the store half of the exit: re-hold the attempt and void its receipt the way
a refused transfer already does (`_fail_transfer_sync`, recovery.py:1138), plus the list of branches cleanup must keep
for an unspent handoff. TASK-6664 wires both into the engine.

## Scope

**Ladder**: R7 · reuses `_fail_transfer_sync` invalidation (recovery.py:1138), `_write_hold_sync` (recovery.py:346), `lock_for` (recovery.py:303), `_unspent_handoffs` rule (recovery.py:1362) · est. 75 LOC

- `RecoveryStore.return_to_review(attempt_uid, execution_id, *, code, cause) -> Dict[str, Any]` (async) and its sync
  helper `_return_to_review_sync`, exactly as spec §2 M2: checks, then steps (1) re-hold (commit point), (2)
  `returned-<payload_digest>.json` + `transfer.json` `{"state": "returned", ...}`, (3) unlink `decision.json` and
  `review.json`.
- `_resolve_sync`: before `prior = _existing()`, unlink `decision.json` (only) when the hold's `returned_digest`
  equals its `payload_digest`.
- `RecoveryStore.unspent_handoff_branches(inventory) -> Set[str]` (sync).
- Store-level tests in `test_delivery_recovery.py`.

**NOT in scope**: any engine change (TASK-6664); an exit for adopted / salvaged / reused handoffs (only `repair` /
`redispatch` carry a route); the two pre-TASK-6594 adopted handoffs of `issue:1b4201b95609` (owner decision: no
withdraw marker); new `ERROR_CODES` (none are needed).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `return_to_review`, `_return_to_review_sync`, void check in `_resolve_sync`, `unspent_handoff_branches` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | five store-level tests |

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `ef39a823bb` (`recovery.py` byte-identical to `dd1f4bafdd`).

### Verified Imports
```python
# recovery.py already imports everything used here (asyncio, contextlib, os, datetime, timezone, Path, typing names
# Any, Dict, Optional, Set) and defines _atomic_write (:110), _canonical, _ATTEMPT_UID_RE (:55). No new import.
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py
class RecoveryReviewError(Exception):  # :73  __init__(self, code: str, message: str); .code, .message
def _atomic_write(path: Path, data: bytes) -> None  # :110
_ATTEMPT_UID_RE  # :55
class RecoveryStore:
    self.root: Optional[Path]; self._held: Dict[str, Dict[str, Any]]  # in-memory holds
    def _attempt_dir(self, attempt_uid: str) -> Path  # :297 (raises RecoveryCaptureError on an unsafe uid)
    def lock_for(self, attempt_uid: str) -> asyncio.Lock  # :303
    def _write_hold_sync(self, attempt_uid: str, record: Dict[str, Any]) -> None  # :346 (atomic hold.json)
    def _read_json(self, path: Path) -> Optional[Dict[str, Any]]  # None when missing or unreadable
    def hold_record(self, attempt_uid: str) -> Optional[Dict[str, Any]]  # :403
    async def pending_attempts(self) -> Dict[str, str]  # :737 (held + snapshot_digest)
    def _load_review_target(self, attempt_uid, execution_id) -> Tuple[Dict[str, Any], RecoverySnapshot, Path]  # :759
    def snapshot_dir(self, attempt_uid: str, digest: str) -> Path  # snapshots/<digest>; manifest.json inside
    def _report_sync(...)  # :836 -- replaces review.json when (digest, revision, owner) differ (:849-850)
    def completed_resolution(self, attempt_uid, execution_id, worktree, task_id, res)  # :909 (None unless the hold is released)
    def _resolve_sync(self, attempt_uid, execution_id, res, classify) -> Tuple[RecoveryReceipt, bool]  # :974
        # record, snapshot, directory = self._load_review_target(...) :977 ; attempt_dir :978 ; prior = _existing() :992 (first of 2)
    async def transfer(self, attempt_uid, execution_id, resolution, *, base_cwd, current_ref) -> Dict[str, Any]  # :1081
    def _fail_transfer_sync(self, attempt_uid: str, code: str, cause: str) -> None  # :1138 (ends :1149)
    def _unspent_handoffs(self, execution_id, task_id, worktree) -> Iterator[Tuple[str, Dict, Path, Dict]]  # :1362
    def pending_seed(self, execution_id: str, task_id: str, worktree: str) -> Optional[Dict[str, Any]]  # :1376 (released holds only)
    async def inventory(self) -> Dict[str, Dict[str, Any]]  # :1482
    @staticmethod
    def owned_by(record: Dict[str, Any], execution_id: str) -> bool  # :1491
# decision.json = RecoveryReceipt dump: attempt_uid, request_id, decision, state, snapshot_digest, revision,
#   report_ref, reviewer_execution_id, payload_digest, path_count, decided_at
# hold.json keys used here: state ("held" | "released"), execution_id, task_id, branch, snapshot_digest, revision, meta
# tests: test_delivery_recovery.py _captured_uid (:1059), _read_all_uid (:1076), _resolution (:460), OWNER / FOREIGN (:422-423);
#   test_second_non_discard_handoff_for_task_is_refused (:1086) shows resolve + transfer at store level
```

### Does NOT Exist
- ~~`RecoveryStore.return_to_review` / `_return_to_review_sync` / `unspent_handoff_branches`~~ — added by this task
- ~~a `returned_digest` hold key, `returned-*.json`, a `"returned"` transfer state~~ — added by this task
- ~~any way to rewrite `decision.json` in place~~ — it is created only by the `os.link` compare-and-swap (:1068); keep it so
- ~~`reject_transfer` for a released hold~~ — `reject_transfer` (:1133) only fits a held attempt; do not reuse it here

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryReviewError",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._write_hold_sync",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._resolve_sync",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._fail_transfer_sync",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._unspent_handoffs",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.pending_seed",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.owned_by",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.lock_for"
  ]
}
```

## Implementation Notes

### Key Constraints
- **Order matters (crash safety).** Step 1 (write `hold.json` held, `revision` + 1, `returned_digest`) is the commit
  point. If the process dies after it, the attempt is already reviewable; the leftover `decision.json` is voided either
  by a retried `return_to_review` (idempotent path) or by the next `_resolve_sync`.
- **The void check in `_resolve_sync` unlinks `decision.json` only** (spec rev 0.2). The reviewer has just read the
  report at the new revision, which wrote a fresh `review.json`; deleting it would fail the decision with
  `recovery_review_required`. A stale `review.json` can never bind: its revision no longer matches.
- Every refusal changes nothing on disk or in `self._held` (check everything before step 1).
- `return_to_review` holds `self.lock_for(attempt_uid)` and does disk work through `asyncio.to_thread`, like `transfer`.
- `unspent_handoff_branches` mirrors `_unspent_handoffs`'s rule (non-discard `decision.json`, no `seeded.json`) but for
  `released` holds of any owner in the given inventory; it does no ownership filtering (keeping more is safe).

## Implementation Blueprint

### Steps (in order)
1. Add `return_to_review` + `_return_to_review_sync` after `_fail_transfer_sync` — *why*: same invalidation shape as a
   refused transfer, so review restarts exactly as it does today after a failed transfer.
2. Add the void check to `_resolve_sync` — *why*: completes a return interrupted after step 1 (AC3).
3. Add `unspent_handoff_branches` — *why*: TASK-6664's cleanup keeps these sources until seeded.
4. Add the tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def _fail_transfer_sync(self, attempt_uid: str, code: str, cause: str) -> None:' recovery.py) — :1138
# AFTER the whole _fail_transfer_sync method (it ends at :1149, before "    def _transfer_precheck_sync("), insert:
    async def return_to_review(self, attempt_uid: str, execution_id: str, *, code: str, cause: str) -> Dict[str, Any]:
        """Re-hold a released, unspent repair/redispatch handoff and void its receipt so it is reviewed again (FEAT-1055).

        Args:
            attempt_uid: The reviewed attempt whose handoff can no longer dispatch.
            execution_id: Owning execution (must own the hold).
            code: Why it returns (e.g. ``recovery_route_unavailable``); stored with the voided receipt.
            cause: Human-readable cause (truncated to 1000 characters).

        Returns:
            The re-held hold record (``state == "held"``, ``revision`` + 1, ``returned_digest``).

        Raises:
            RecoveryReviewError: ``recovery_scope_mismatch`` (unknown or foreign attempt), ``recovery_conflict`` (not an
                unspent repair/redispatch handoff), ``recovery_stale`` (its snapshot is gone). Nothing changes on a refusal.
        """
        async with self.lock_for(attempt_uid):
            record = await asyncio.to_thread(self._return_to_review_sync, attempt_uid, execution_id, code, cause)
            self._held[attempt_uid] = record
            return record

    def _return_to_review_sync(self, attempt_uid: str, execution_id: str, code: str, cause: str) -> Dict[str, Any]:
        if self.root is None or not _ATTEMPT_UID_RE.fullmatch(attempt_uid or ""):
            raise RecoveryReviewError("recovery_scope_mismatch", "no durable recovery root or an unsafe attempt uid")
        directory = self._attempt_dir(attempt_uid)
        hold = self._read_json(directory / "hold.json")
        if not hold or not execution_id or not self.owned_by(hold, execution_id):
            raise RecoveryReviewError(
                "recovery_scope_mismatch", f"attempt {attempt_uid} is not owned by execution {execution_id}"
            )
        receipt = self._read_json(directory / "decision.json") or {}
        if hold.get("state") == "held" and hold.get("returned_digest"):
            # FILL IN: idempotent retry -- if receipt.get("payload_digest") == hold["returned_digest"] (a return that
            #   stopped after step 1), run steps 2 and 3 below for that receipt; then return hold unchanged
            #   (never bump the revision twice) -- bounded by AC2
            ...
        if (
            hold.get("state") != "released"
            or receipt.get("decision") not in ("repair", "redispatch")
            or (directory / "seeded.json").exists()
        ):
            raise RecoveryReviewError(
                "recovery_conflict", "only an unspent repair or redispatch handoff can return to review"
            )
        digest = str(hold.get("snapshot_digest") or "")
        if not digest or not (self.snapshot_dir(attempt_uid, digest) / "manifest.json").is_file():
            raise RecoveryReviewError("recovery_stale", f"the reviewed snapshot of attempt {attempt_uid} is gone")
        payload_digest = str(receipt.get("payload_digest", ""))
        record = dict(hold, state="held", revision=int(hold.get("revision", 1)) + 1, returned_digest=payload_digest)
        self._write_hold_sync(attempt_uid, record)  # (1) commit point: reviewable from here on
        # FILL IN: (2) _atomic_write(directory / f"returned-{payload_digest}.json", _canonical({"receipt": receipt,
        #   "code": code, "cause": cause[:1000], "returned_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}))
        #   and _atomic_write(directory / "transfer.json", _canonical({"state": "returned", "code": code,
        #   "cause": cause[:1000], "request_id": receipt.get("request_id", "")}));
        #   (3) unlink decision.json and review.json, each under contextlib.suppress(OSError), as _fail_transfer_sync does.
        #   Put steps 2-3 in one private helper so the idempotent branch above reuses it -- bounded by AC1
        return record

# occurrences: 2 (verified: grep -c '        prior = _existing()' recovery.py) — :992 and :1070. Use the FIRST, in
# _resolve_sync; it is the one right after:
#            raise RecoveryReviewError(
#                "recovery_conflict", f"attempt {attempt_uid} already has a different recorded decision"
#            )
#
#        prior = _existing()        <- insert BEFORE this line:
        returned = record.get("returned_digest")
        if returned:
            stored = self._read_json(attempt_dir / "decision.json") or {}
            if stored.get("payload_digest") == returned:
                # FEAT-1055: finish a return that stopped after re-holding. decision.json only -- review.json now
                # holds the reviewer's fresh report at the new revision.
                with contextlib.suppress(OSError):
                    os.unlink(attempt_dir / "decision.json")

# occurrences: 1 (verified: grep -c '    def pending_seed(self, execution_id: str, task_id: str, worktree: str) -> Optional[Dict[str, Any]]:' recovery.py) — :1376
# BEFORE pending_seed, insert:
    def unspent_handoff_branches(self, inventory: Dict[str, Dict[str, Any]]) -> Set[str]:
        """Branches of released holds in *inventory* whose non-discard handoff is not seeded yet (sync, disk reads).

        FEAT-1055: cleanup keeps these sources (and so their snapshots) until the handoff is seeded, because a handoff
        that can no longer dispatch returns to review and needs its snapshot.
        """
        # FILL IN: for uid, rec in inventory.items(): skip unless rec.get("state") == "released" and rec.get("branch");
        #   directory = self._attempt_dir(uid) (skip on RecoveryCaptureError); receipt = self._read_json(directory /
        #   "decision.json"); keep str(rec["branch"]) when receipt and receipt.get("decision") != "discard" and not
        #   (directory / "seeded.json").exists() -- bounded by AC4
```
**Why**: `decision.json` stays create-once (`os.link`); a new decision is a new compare-and-swap after the void. The
revision bump makes a replay of the returned request fail `recovery_stale` and forces a fresh full report, exactly as
after a refused transfer. `pending_seed` ignores the attempt while it is held, and `pending_attempts` lists it again.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)
```python
# append at the end of the file (after TASK-6662's additions); reuse _captured_uid, _read_all_uid, _resolution, OWNER, FOREIGN.
# A local helper resolves a "repair" on a captured attempt and transfers it, so the hold is released and unspent:
# copy the resolve + transfer calls of test_second_non_discard_handoff_for_task_is_refused (:1086).

async def test_return_to_review_reopens_an_unspent_handoff(tmp_path: Path) -> None:
    """FEAT-1055 M2: a released, unspent repair handoff is re-held, its receipt voided, and can be decided again."""
    # FILL IN per spec §4 row: hold held, revision + 1, returned_digest set; decision.json / review.json gone;
    #   returned-<digest>.json present; transfer.json state "returned"; uid in await store.pending_attempts();
    #   store.pending_seed(OWNER, task, wt) is None; replaying the old resolution -> RecoveryReviewError "recovery_stale";
    #   a full report (_read_all_uid) + a discard (every path "exclude") -> accepted, hold released -- bounded by AC1

async def test_return_to_review_refuses_spent_foreign_or_routeless_handoffs(tmp_path: Path) -> None:
    """Seeded -> recovery_conflict; discard / adopt receipt -> recovery_conflict; FOREIGN -> recovery_scope_mismatch;
    snapshots/ removed -> recovery_stale; hold.json and decision.json bytes unchanged after each refusal."""

async def test_return_to_review_is_idempotent(tmp_path: Path) -> None:
    """Two calls return the same record; the revision moves once."""

async def test_interrupted_return_is_completed_by_the_next_resolution(tmp_path: Path) -> None:
    """Simulate step 1 only (store._write_hold_sync with state held, revision + 1, returned_digest; keep decision.json);
    a full report + a new discard decision is accepted (not recovery_conflict), and review.json survives the void."""

async def test_unspent_handoff_branches(tmp_path: Path) -> None:
    """Lists a released, unseeded repair handoff's branch; omits discard, seeded and held attempts."""
```

### FILL IN checklist
- [ ] idempotent branch of `_return_to_review_sync` — AC2
- [ ] steps 2 and 3 (one private helper) — AC1
- [ ] `unspent_handoff_branches` body — AC4
- [ ] the five tests — AC1-AC4

## Acceptance Criteria

- [ ] AC1 (spec AC6) `return_to_review` re-holds a released, unspent `repair` / `redispatch` handoff (revision + 1,
      `returned_digest`), voids `decision.json` / `review.json`, keeps the candidate directory and `review-<digest>.json`,
      writes `returned-<digest>.json` and a `"returned"` transfer state, and updates `self._held`.
- [ ] AC2 (spec AC7) it refuses every other state with `recovery_scope_mismatch` / `recovery_conflict` / `recovery_stale`
      and changes nothing on a refusal; a repeated call returns the same record and finishes an interrupted return.
- [ ] AC3 (spec AC8) `_resolve_sync` voids a leftover `decision.json` of an interrupted return (never `review.json`); a
      replay of the returned request fails `recovery_stale`; `decision.json` is still only created by the `os.link` CAS.
- [ ] AC4 (spec AC9) `unspent_handoff_branches` lists exactly the released, unseeded, non-discard handoffs of the inventory.
- [ ] AC5 the five tests exist and pass; every Validation Command passes; `ruff check` and `black --check` are clean on
      the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
async def test_return_to_review_reopens_an_unspent_handoff(tmp_path): ...
async def test_return_to_review_refuses_spent_foreign_or_routeless_handoffs(tmp_path): ...
async def test_return_to_review_is_idempotent(tmp_path): ...
async def test_interrupted_return_is_completed_by_the_next_resolution(tmp_path): ...
async def test_unspent_handoff_branches(tmp_path): ...
```

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-fixes-7 --feature-id FEAT-1055`)
2. **Read the spec** at the path listed above for full context (§2 is the design, §7 the constraints)
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/sdd-coder-engine-fixes-7.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6663 sdd-coder-engine-fixes-7 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

## Completion Note


- Task: TASK-6663
- Feature: sdd-coder-engine-fixes-7
- Implementation SHA: 1c1970bc1b7aeeb680360e0ce0d86c9acee2f1c8
- Closed at (UTC): 2026-12-19T19:14:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 154s · Tokens: 1757497 in / 9698 out |
