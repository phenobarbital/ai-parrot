---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, recovery, routing, ledger-fix]
docs:
  policy: none
---

# Feature Specification: sdd-coder engine fixes 7 (one dispatchability rule for reviewed recovery decisions)

**Feature ID**: FEAT-1055
**Date**: 2026-12-19
**Author**: /sdd-fix (agent:sdd-fix:69060af3), delegated spec authoring
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:27ef2448bf0c` (primary), `issue:b3136d2e63e1`, `issue:d1cfabe8459b`, `issue:93317a35e1f8`

> Ledger-driven fix. Drains `/sdd-fix` group `fixgroup:b3d88ddef3bd` (lane `sdd`, `max_severity` major; the open
> parents FEAT-1046 / FEAT-1049 only hit these bugs, their scopes do not contain these files). Every issue was
> re-triaged against `origin/dev` @ `337d02573e`, whose `sdd_coder/` code is identical to the FEAT-1047 merge
> `dd1f4bafdd` (PR #2434). Most of the group shipped before this spec, in FEAT-1050's review fix `446e16489b` and
> TASK-6602 `1d5cccc93e` (both merged by `548a164d2d`, PR #2433, at 09:16 UTC, after the FEAT-1049 runs that filed
> the issues):
> - **Fixed, not in this spec**: `issue:2bf593dceab5` (a reviewed repair of a standard task may return to its plain
>   seat), `issue:b02ae2f5c3a3` (a recorded decision skips the route/budget re-check; `_recovery_target` runs first),
>   `issue:c72779d798db` (the seeded brief carries `remaining_work` / `repair_unsuitable`) — all `446e16489b`;
>   `issue:1b4201b95609` (a second non-discard handoff for a task is refused) — TASK-6594 `257c883406`.
> - **Partly fixed, remainder in scope**: `issue:27ef2448bf0c` (kind limit shipped; seat admissibility missing),
>   `issue:b3136d2e63e1` and `issue:d1cfabe8459b` (both concrete routes now dispatch; a recorded decision that can no
>   longer dispatch still has no exit; a reviewed redispatch ignores the FEAT-1047 ladder), `issue:93317a35e1f8`
>   (five of six cleanups shipped).
>
> Evidence for every claim below: ad-hoc proofs run against the origin/dev code (scratch file, not committed):
> `test_p1`..`test_p8` in the /sdd-fix session's scratch directory, all green, plus the repo tests named in each item.

---

## 1. Motivation & Business Requirements

### Problem Statement

All paths below are under `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/` unless stated otherwise. Line numbers are `origin/dev` @ `337d02573e`.

What already holds: `_reviewed_route_labels` (`engine.py:4816`) is the one route rule used at decision time
(`_resolve_owned`, `engine.py:4643`) and at dispatch (`_reviewed_seat`, `engine.py:4852`). It limits labels to the
seat kind the plan dispatches the task on, lets a `repair` of a `standard` task return to its plain seat with
`complexity.strong_models` set, and keeps a native standard task off strong seats
(`test_engine_dispatch.py::TestComplexityDispatchAdmission::test_reviewed_route_labels_match_dispatchable_seats`, green).
`_reviewed_escalation` (`engine.py:2905`) admits a strong seat for a reviewed plain-to-strong redispatch
(`test_engine_validation_gate.py::test_red_after_same_seat_repair_escalates`, green). A plain-seat repair with strong
models set dispatches and merges end to end (scratch proof `test_p7`).

**A. The route rule ignores seat admissibility (`issue:27ef2448bf0c`, major, remainder).** `_reviewed_route_labels`
filters `pool.seats`, every seat of the execution. `ExecutionPool.select_free_seat` (`pool.py:547`, per-seat checks at
`pool.py:592-599`) skips a seat with no model identity, an unavailable or suspended seat view, a probe-failed seat and
an excluded key. A pool suspension lasts for the rest of the execution (`ExecutionPool.suspend`, `pool.py:433`). So a
`repair` whose original seat was suspended earlier passes `resolve_recovery`, and every later `coder_run_chunk` /
`coder_prepare_native` fails with `seat_busy` ("no eligible seat available for this reviewed decision",
`engine.py:4873`), which reads as transient. Scratch proof `test_p3_repair_on_suspended_seat_is_accepted_then_never_dispatches`.

**B. A recorded decision that can no longer dispatch has no exit (`issue:b3136d2e63e1`, `issue:d1cfabe8459b`, major,
remainder).** Both issues end with "the recorded decision cannot be changed (`recovery_conflict`), so the task and its
dependents stay blocked". Their concrete routes are fixed (above): FEAT-1049 TASK-6616's plain repair and TASK-6620's
plain-to-strong redispatch dispatch once the MCP server runs current code, so no recorded decision needs a migration.
The dead end itself is unchanged for any recorded `repair` / `redispatch` whose seats stop being dispatchable after
the decision (a suspension later in the execution, a seat gone after a restart): `transfer` (`recovery.py:1081`)
already released the hold, `recovery_report` / `resolve_recovery` need a held attempt (`_load_review_target`,
`recovery.py:759`), a different decision is refused (`recovery_conflict`, scratch proof `test_p3` tail), and the unspent
seed blocks every fresh attempt. On top of that, the first `coder_cleanup` after the transfer removes the released
source branch and purges its snapshot (`engine.py:4968`), and the sdd-worker calls `coder_cleanup` after every chunk,
so the reviewed source usually cannot be read again either.

**C. A reviewed redispatch ignores the FEAT-1047 retry ladder (`issue:d1cfabe8459b`, current shape).**
`_reviewed_route_labels` calls `_eligible_retry_labels_for_id` (`engine.py:2818`) without `failed_seat`, which keeps
the legacy strong-only set whenever `cheap_models` is set, although the held seat is known
(`hold.meta.seat_label`). With `cheap_models` and no `strong_models`, every reviewed redispatch is refused with
`recovery_route_unavailable`, even from a cheap seat whose automatic retry rung is plain; with both set, a cheap-held
redispatch jumps to strong and skips the plain rung. Scratch proofs `test_p4` and `test_p8` (ladder from the cheap
seat: the plain labels; reviewed route: `set()` / `{"strong"}`). Admission already follows the ladder
(`_reviewed_escalation` uses `_escalates`, `engine.py:2866`), so only the route rule is off.

**D. One duplicated filter left (`issue:93317a35e1f8`, low, remainder).** Items 1, 3, 4, 5 and 6 shipped
(`_unspent_handoffs`, `recovery.py:1362`; `hold_record` through `asyncio.to_thread` without the dead
`_recovery_meta` operand; `attempts.append`; `_taken_attempt_numbers`; the two blank lines — `446e16489b`,
`32f3cdeede`). Item 2 extracted `_pending_uids` (`engine.py:4541`) for the sibling diagnostic, but
`_require_no_pending_recovery` (`engine.py:4545`) still repeats the same filter (`engine.py:4552`).

### Goals
1. One rule decides whether a reviewed `repair` / `redispatch` can dispatch. It runs when the decision is recorded and
   again at dispatch, and it counts only seats the execution pool can admit (a busy seat still counts).
2. A reviewed redispatch of a standard task held on a cheap or plain seat targets the rung the automatic retry ladder
   would use from that seat.
3. A recorded repair or redispatch that can no longer dispatch goes back to review, losslessly, and the reviewer decides
   again with the existing `coder_recovery_report` / `coder_resolve_recovery` tools.
4. The source of an unspent reviewed handoff (branch, sub-worktree, snapshot) is kept until the handoff is seeded.
5. The pending-attempt filter exists once.

### Non-Goals (explicitly out of scope)
- The four fixed issues above (closed on their commits by the orchestrator).
- An exit for two adopted handoffs recorded before TASK-6594 (`issue:1b4201b95609`'s legacy state): the FEAT-1050 owner
  decision "no withdraw marker" stands; the workaround stays `coder_end_execution`, then a new execution. M2 returns a
  handoff to review only for a route failure.
- `issue:455ae7a3d8ea`, `issue:fcc2dacb12d0`, `issue:929eb6ae03a9` (same files, not this group). M1 reuses
  `_eligible_retry_labels_for_id` and `_retry_stage_of` instead of adding tier logic, so 929eb6ae03a9 does not get harder.
- A seeded handoff whose task contract changed (`_reviewed_seed` raises `recovery_scope_mismatch`, `engine.py:4711`):
  same no-exit shape, but no ledger issue; to be filed separately.
- The "BannedImport" label of a plain syntax error (a side note in `issue:b3136d2e63e1`, scratch proof `test_p6`:
  `check_banned_imports` reports the syntax error and `_classify_failure_reason` maps it to `fidelity_violation`): to
  be filed separately.
- Worker guidance edits: the new behaviour reuses existing tools and codes (`recovery_review_required`,
  `recovery_route_unavailable`) and its messages say what to do. No host-applied task.

---

## Post-review amendment (2026-12-19, owner request "fix all issues first")

The review findings and two of the items listed as Non-Goals above are fixed on this branch. Where this section and
§1/§2 differ, this section wins.

- **M1 route ladder** (`issue:409e8fe608b6`): when no seat of the ladder's next rung can be admitted, a reviewed
  redispatch targets the strong seats, as an empty rung does.
- **Planning** (`issue:a5ca66813c2d`): `plan()` offers only labels its assigner holds. A reviewed repair/redispatch
  whose ordinary seats cannot be placed is planned on its route seats, or returned to review by `plan()` itself when
  the route has none (routing block `recovery_review_required`). A task whose eligible seats are only busy is blocked
  as `seat_busy`. `plan()` no longer raises `ValueError` for either.
- **Seat kind**: the reviewed route covers MCP and native seats and `plan()` places the task from it, so a repair is
  never voided because rotation pointed at the other kind. Dispatch reports `plan_stale` if the plan's kind no longer
  has a route seat. A native standard task still never runs on a strong seat.
- **Assigner cache**: a seat released after the assigner was built rejoins it, keeping the rotation position.
- **Changed task contract** (was a Non-Goal): a repair/redispatch whose files left the contract returns to review with
  `recovery_scope_mismatch`. `adopt` / `salvage` handoffs keep the old refusal.
- **Syntax errors** (was a Non-Goal): the import gate labels an unparsable delivery `DeliverySyntaxError:`, which does
  not suspend the model. The merge outcome stays `fidelity_violation`.
- **Also**: a failed receipt void after `return_to_review`'s commit point is logged, not raised, and a verified
  transfer is reused only for the same `request_id` (`issue:4dbfbf57fbcc`); the duplicated predicates and the missing
  `seat_busy` test (`issue:c13ccdd4548f`); the `black` failure in `engine.py` (`issue:7b254aa4f589`).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:980db3196827d3b62bccb62228d93b99da66de3be587f2697202d80da9577cc0 evaluation_digest=sha256:0c6672422b385f38d3f75989c97a45f806fe8c86ba9aee9c2df9143bd37094db rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — One dispatchability rule (A, C, D).**
- `pool.py`: `ExecutionPool.is_dispatchable(seat: RosterSeat) -> bool`, sync and lock-free (it only reads): True when
  `effective_key(seat)` is not `None`, the seat view for that key exists and is `available`, not `suspended`, not
  `probe_unavailable`, and the key is in neither `_initial_exclusions` nor `_local_exclusions`. A busy key does not
  matter. `select_free_seat` calls it instead of its inline per-seat checks (`pool.py:592-599`); its behaviour is
  unchanged.
- `engine.py` `_reviewed_route_labels`:
  - every returned label also satisfies `pool.is_dispatchable(seat)`;
  - for `decision == "redispatch"` of a `standard` task whose held seat is in `pool.seats` and is not strong
    (`is_strong_seat`), the allowed set is `_eligible_retry_labels_for_id(ctx, task_id, execution_id=execution_id,
    failed_seat=<held seat>)`, the automatic ladder's next rung (cheap → plain → strong, an empty plain rung skips to
    strong). Every other case keeps `failed_seat=None`. Without `cheap_models` that helper ignores `failed_seat`, so
    rosters without a cheap policy route exactly as today;
  - the docstring states the rule.
- Effect at decision time: `_resolve_owned` refuses a `repair` / `redispatch` whose seats are all undispatchable with
  the existing `recovery_route_unavailable`, before any receipt. A busy seat is still never a refusal.
- `_require_no_pending_recovery` builds its list with `await self._pending_uids(task_id)`.

**M2 — Return a recorded handoff to review (B), `recovery.py`.**
- `RecoveryStore.return_to_review(attempt_uid, execution_id, *, code, cause) -> Dict[str, Any]`: async, under
  `self.lock_for(attempt_uid)`, disk work in a sync `_return_to_review_sync` through `asyncio.to_thread`, then
  `self._held[attempt_uid] = record`. Returns the re-held hold record. Checks, each refusing with nothing changed:
  - `root` configured, `attempt_uid` matches `_ATTEMPT_UID_RE`, `hold.json` readable, `execution_id` non-empty and
    `owned_by(hold, execution_id)` → else `RecoveryReviewError("recovery_scope_mismatch", ...)`;
  - hold already `held` with a `returned_digest` → idempotent retry: when `decision.json` still carries that digest
    (a return that stopped after step 1) finish steps 2 and 3, then return the record; the revision never moves twice;
  - hold `released`, `decision.json` present with `decision` in (`repair`, `redispatch`), no `seeded.json` → else
    `recovery_conflict` ("only an unspent repair or redispatch handoff can return to review");
  - `snapshots/<hold.snapshot_digest>/manifest.json` exists → else `recovery_stale` ("the reviewed snapshot is gone").
- Steps, in this order: (1) commit point: write `hold.json` with `state="held"`, `revision` + 1 and
  `returned_digest=<receipt payload_digest>` (`_write_hold_sync`); (2) write `returned-<payload_digest>.json`
  (canonical: the old receipt, `code`, `cause[:1000]`, `returned_at`) and `transfer.json` =
  `{"state": "returned", "code", "cause", "request_id"}`; (3) unlink `decision.json` and `review.json` (OSError
  suppressed), exactly as `_fail_transfer_sync` (`recovery.py:1138`) does after a refused transfer. The candidate
  directory and `review-<digest>.json` stay.
- `_resolve_sync`, before `prior = _existing()` (`recovery.py:992`): when `record.get("returned_digest")` equals the
  stored `decision.json` `payload_digest`, unlink `decision.json` only (finishes a return that stopped after step 1).
  Never `review.json` there: the reviewer has just read the report at the new revision, and `_report_sync`
  (`recovery.py:849`) already replaces a review record of an older revision, so a stale one can never bind. A replay of the returned request then fails with `recovery_stale` (the revision moved), and a
  new decision needs a fresh full report, as after a refused transfer.
- `RecoveryStore.unspent_handoff_branches(inventory: Dict[str, Dict[str, Any]]) -> Set[str]` (sync): the `branch` of
  every `released` hold in *inventory* whose `decision.json` is not a `discard` and that has no `seeded.json`.

**M3 — Use it at dispatch and in cleanup (B), `engine.py`.**
- `_reviewed_seat`: when `_reviewed_route_labels` returns an empty set, call
  `_return_handoff_to_review(ctx, task_id, execution_id, seed, cause)` instead of selecting. It:
  - awaits `self._recovery.return_to_review(seed["uid"], execution_id, code="recovery_route_unavailable", cause=cause)`;
  - restores `self._recovery_meta[uid]` from the returned hold record with the mapping `begin_execution` uses
    (`engine.py:879-888`), extracted into `_recovery_meta_from_hold(uid, rec, execution_id, worktree)` and used by both,
    plus `"diagnostic": f"returned to review: {cause}"`;
  - raises `CoderFailure("recovery_review_required", <message>, attempt_uid=uid, attempt_uids=[uid])`; the message names
    the task, the decision, the held seat, why no seat can run it, and says to read every page with
    `coder_recovery_report` and record a new decision with `coder_resolve_recovery`;
  - when `return_to_review` raises `RecoveryReviewError`, raises `CoderFailure("recovery_route_unavailable", ...)`
    naming the cause, the store's refusal, and the remaining exit (`coder_end_execution`, then a new execution).
  A non-empty route whose seats are all busy still raises `seat_busy` (transient).
- `_require_cleanup_clear` returns the held branches plus
  `await asyncio.to_thread(self._recovery.unspent_handoff_branches, inventory)`. Cleanup therefore keeps the branch and
  sub-worktree of an unspent handoff, so the purge (`engine.py:4968`, "released and removed") never reaches its snapshot;
  once seeded, the next cleanup removes and purges it as today. It never raises for an unspent handoff.

### Integration Points
| Point | Change |
|---|---|
| `coder_resolve_recovery` | `recovery_route_unavailable` also when every seat of the route is suspended, excluded, probe-failed or model-less; a cheap-held redispatch routes to the plain rung. |
| `coder_run_chunk` / `coder_prepare_native` | A recorded repair/redispatch that can no longer dispatch returns `recovery_review_required` (with `attempt_uids`) instead of `seat_busy` forever; `recovery_route_unavailable` when it cannot return to review. |
| `coder_recovery_report` | A returned attempt is reportable again, at `revision` + 1. |
| `coder_cleanup` | `kept` includes the source branch of an unspent handoff. |

### Data Models
No Pydantic model changes. `hold.json` gains the optional key `returned_digest`; `transfer.json` gains the state
`"returned"`; a new per-attempt file `returned-<payload_digest>.json`. `ERROR_CODES` is unchanged.

### New Public Interfaces
`ExecutionPool.is_dispatchable`, `RecoveryStore.return_to_review`, `RecoveryStore.unspent_handoff_branches` (engine
internals; no MCP tool signature changes).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: dispatchability rule | R6 | `ExecutionPool.select_free_seat` per-seat checks — verified: `pool.py:596`; `_eligible_retry_labels_for_id` `failed_seat` ladder — `engine.py:2818`; `_reviewed_route_labels` — `engine.py:4816`; `_pending_uids` — `engine.py:4541` | Goals 1, 2, 5; AC1-AC5 | 1 pool method, 2 conditions, 1 call | ~30 |
| M2: return to review | R7 | refused-transfer invalidation `_fail_transfer_sync` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1138`; `_write_hold_sync` — `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:346`; `lock_for` — `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:303`; `_unspent_handoffs` — `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1362`. Nothing re-holds a released attempt: Does NOT Exist `RecoveryStore.return_to_review` (query: `grep -rn -E "def return_to_review|returned_digest|def unspent_handoff_branches" packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/`) | Goals 3, 4; AC6-AC9 | 1 async method + sync helper, 1 guard, 1 helper | ~75 |
| M3: dispatch-time return | R6 | `_reviewed_seat` — `engine.py:4852`; `_require_cleanup_clear` — `engine.py:4006`; `begin_execution` meta mapping — `engine.py:880` | Goals 3, 4; AC10-AC12 | 2 helpers (1 extracted), 2 call-site changes | ~45 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 1 · deferred 0 · est. new LOC ~150

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | method name and checks, ladder condition and the unchanged no-cheap path fixed in §2 | |
| M2 | yes | preconditions, error codes, file names, step order and the void check fixed in §2 | |
| M3 | yes | helper names, codes, message content and the cleanup union fixed in §2 | |

### Module 1: dispatchability rule
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: `ExecutionPool.is_dispatchable` and `select_free_seat` (pool); `_reviewed_route_labels` and
  `_require_no_pending_recovery` (engine)
- **Depends on**: existing code only
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py  (modifies ExecutionPool, pool.py:542)
  def is_dispatchable(self, seat: RosterSeat) -> bool:
      """Whether *seat* could be admitted now or once free: model identity, available, not suspended, not
      probe-failed, key not excluded (initial or local). A busy seat is dispatchable."""
  ```
- **Tests**: `test_pool.py`, `test_pool_encapsulation.py`, `test_engine_dispatch.py`, `test_delivery_recovery.py`

### Module 2: return to review
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`
- **Responsibility**: `RecoveryStore.return_to_review`, `_return_to_review_sync`, the void check in `_resolve_sync`,
  `unspent_handoff_branches`
- **Depends on**: existing code only
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py  (modifies RecoveryStore, recovery.py:229)
  async def return_to_review(self, attempt_uid: str, execution_id: str, *, code: str, cause: str) -> Dict[str, Any]:
      """Re-hold a released, unspent repair/redispatch handoff and void its receipt so it is reviewed again.

      Raises:
          RecoveryReviewError: recovery_scope_mismatch (unknown or foreign), recovery_conflict (not an unspent
              repair/redispatch handoff), recovery_stale (snapshot gone). Nothing changes on a refusal.
      """

  def unspent_handoff_branches(self, inventory: Dict[str, Dict[str, Any]]) -> Set[str]:
      """Branches of released holds whose non-discard handoff is not seeded yet (sync, disk reads)."""
  ```
- **Tests**: `test_delivery_recovery.py`

### Module 3: dispatch-time return
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: `_reviewed_seat`, `_return_handoff_to_review`, `_recovery_meta_from_hold` (used by
  `begin_execution`), `_require_cleanup_clear`
- **Depends on**: Module 1, Module 2
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py  (modifies SddCoderEngine)
  async def _return_handoff_to_review(
      self, ctx: _FeatureCtx, task_id: str, execution_id: str, seed: Dict[str, Any], cause: str
  ) -> NoReturn:
      """Send a recorded handoff that can no longer dispatch back to review; always raises CoderFailure
      (recovery_review_required, or recovery_route_unavailable when the store refuses)."""

  @staticmethod
  def _recovery_meta_from_hold(
      uid: str, rec: Dict[str, Any], execution_id: str, worktree: str
  ) -> Optional[Dict[str, str]]:
      """The _recovery_meta entry begin_execution builds for an adopted hold; None without a task_file."""
  ```
- **Tests**: `test_delivery_recovery.py`, `test_engine_plan_merge.py`

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_return_to_review_reopens_an_unspent_handoff` | 2 | Resolve `repair`, transfer verified → `return_to_review` → hold `held`, revision + 1, `returned_digest` set, `decision.json` / `review.json` gone, `returned-<digest>.json` and `transfer.json` state `returned`; `pending_attempts()` lists it; `pending_seed` → `None`; replaying the old resolution → `recovery_stale`; a full report plus a `discard` → accepted and released. |
| `test_return_to_review_refuses_spent_foreign_or_routeless_handoffs` | 2 | Seeded → `recovery_conflict`; `discard` / `adopt` receipt → `recovery_conflict`; another owner → `recovery_scope_mismatch`; `snapshots/` removed → `recovery_stale`; files unchanged after each refusal. |
| `test_return_to_review_is_idempotent` | 2 | A second call returns the same record; the revision moves once. |
| `test_interrupted_return_is_completed_by_the_next_resolution` | 2 | Hold re-held with `returned_digest` while `decision.json` is still present (step 1 only) → full report + new decision → accepted (not `recovery_conflict`). |
| `test_unspent_handoff_branches` | 2 | Lists a released, unseeded `repair` handoff; omits discard, seeded and held attempts. |

> M1 and M3 change existing routing and cleanup sites (R6); their behaviour tests are listed under Integration Tests.

### Integration Tests
| Test | Description |
|---|---|
| `test_is_dispatchable_counts_busy_but_not_suspended_seats` (`test_pool.py`) | Healthy seat → True; admitted (busy) → True; after `suspend` → False; seat without a model identity → False. |
| `test_public_api_surface_exists` (`test_pool_encapsulation.py`) | Gains `"is_dispatchable"`; `test_engine_has_no_private_pool_access` stays green. |
| `test_reviewed_route_labels_skip_undispatchable_seats` (`test_engine_dispatch.py`, `TestComplexityDispatchAdmission`) | Suspend `plain-a`: `repair` from `plain-a` → `set()`; suspend `strong`: `redispatch` from `plain-a` → `set()`; a busy seat stays in the set. Fails on dev. |
| `test_reviewed_redispatch_follows_the_retry_ladder` (`test_engine_dispatch.py`) | Cheap policy only: cheap-held redispatch → the plain labels; cheap + strong: cheap-held → plain labels, plain-held → `{"strong"}`, strong-held → the other strong seats; no cheap policy → unchanged (`{"strong"}` with strong models). Fails on dev (proof `test_p8`). |
| `test_reviewed_repair_refused_when_its_seat_is_suspended` (`test_delivery_recovery.py`) | Captured hold on seat `a`, suspend `a`, `repair` → `recovery_route_unavailable`, no `decision.json`. Fails on dev (proof `test_p3`). |
| `test_undispatchable_recorded_repair_returns_to_review` | Seat `a` leaves work and fails → `repair` recorded and transferred → suspend `a`, `plan` → `run_chunk` raises `recovery_review_required` with `attempt_uids == [uid]`; `recovery_report` pages at the new revision; `redispatch` (with `repair_unsuitable`) → `run_chunk` merges on `b`. Fails on dev (`seat_busy` forever, proof `test_p3`). |
| `test_return_falls_back_to_route_unavailable_without_snapshot` | Same, with the snapshot directory deleted → `recovery_route_unavailable` whose message names `coder_end_execution`. |
| `test_cleanup_keeps_the_source_of_an_unspent_handoff` | After the transfer, `cleanup` keeps the source branch (in `kept`) and its snapshot; after the seeded attempt merges, the next `cleanup` removes it and purges the snapshot. Fails on dev. |
| `test_resolution_replay_and_dispatch`, `test_second_non_discard_handoff_for_task_is_refused`, `test_reviewed_route_unavailable_is_refused_at_decision` | Existing; stay green. |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool_encapsulation.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py
markers: none

### Test Data / Fixtures
Reuse `test_delivery_recovery.py` (`_CountingBuilder` with `leave_then_fail`, `_engine`, `_read_pages`, `_decision`,
`_captured_uid`, `_resolution`, `EXEC_ID`, `OWNER`), `test_engine_dispatch.py`
(`TestComplexityDispatchAdmission._escalation_roster`, `fake_builder_factory`) and the `test_pool.py` fixtures
(`mock_suspension_store`, `sample_roster`, `sample_seats`). A suspension is a `SuspensionRecord` passed to
`ExecutionPool.suspend` (see `test_pool.py::test_suspend_first_failure`); after it, call `engine.plan` again (the
pool generation moved).

### Validation Notes
> Run from the feature worktree with `PYTHONPATH=packages/ai-parrot/src` (the shared venv is editable-installed
> against the main checkout). Baseline: every Validation Contract file on `origin/dev` @ `337d02573e`, see §8.

## 5. Acceptance Criteria
- [ ] AC1 `ExecutionPool.is_dispatchable` exists, ignores busy state, and `select_free_seat` uses it with unchanged behaviour.
- [ ] AC2 `_reviewed_route_labels` returns only dispatchable seats, for both `resolve_recovery` and dispatch.
- [ ] AC3 `repair` / `redispatch` whose seats are all undispatchable are refused at decision time with
      `recovery_route_unavailable` and no `decision.json`; a busy seat is never a refusal.
- [ ] AC4 A reviewed redispatch of a standard task held on a cheap or plain seat targets the ladder rung from that seat;
      rosters without `cheap_models` route exactly as before.
- [ ] AC5 `_require_no_pending_recovery` uses `_pending_uids`; its message and `attempt_uids` are unchanged.
- [ ] AC6 `RecoveryStore.return_to_review` re-holds a released, unspent repair/redispatch handoff (revision + 1,
      `returned_digest`), voids `decision.json` / `review.json`, keeps the candidate and writes
      `returned-<digest>.json` and a `returned` transfer state.
- [ ] AC7 It refuses every other state with the codes of §2 M2 and changes nothing on a refusal; a repeated call is a no-op.
- [ ] AC8 `_resolve_sync` completes an interrupted return; a replay of the returned request fails `recovery_stale`;
      `decision.json` is still only ever created by the compare-and-swap link.
- [ ] AC9 `unspent_handoff_branches` lists exactly the released, unseeded, non-discard handoffs of the inventory.
- [ ] AC10 At dispatch, a recorded repair/redispatch with an empty route returns to review and raises
      `recovery_review_required` (with `attempt_uids`); `_recovery_meta` is restored; a busy-only route still raises `seat_busy`.
- [ ] AC11 When the store refuses the return, dispatch raises `recovery_route_unavailable` naming `coder_end_execution`.
- [ ] AC12 `coder_cleanup` keeps the source of an unspent handoff and purges it after the handoff is seeded and the source removed.
- [ ] AC13 Every test of §4 exists; the ones marked "fails on dev" fail without the fix; all Validation Contract files
      pass; `ruff check` and `black --check` are clean on the changed files.

## 6. Codebase Contract

Verified against `origin/dev` @ `337d02573e` (`sdd_coder/` identical to `dd1f4bafdd`).

### Verified Imports
```python
# engine.py already imports (no new import needed):
from parrot.flows.dev_loop.sdd_coder.roster import is_cheap_seat, is_strong_seat, eligible_seats  # engine.py:153-162
from parrot.flows.dev_loop.sdd_coder.pool import effective_key, ExecutionPool, roster_fingerprint, SeatBusyError  # engine.py:163
from parrot.flows.dev_loop.sdd_coder.recovery import RecoveryCaptureError, RecoveryReviewError, RecoveryStore  # engine.py:118
# engine.py needs typing.NoReturn only if the skeleton annotation is kept (else annotate -> None and always raise)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py
def effective_key(seat: RosterSeat) -> Optional[ModelKey]  # :56
class ExecutionPool:
    async def suspend(self, record: SuspensionRecord) -> SuspensionReceipt  # :433 (rest-of-execution local exclusion)
    def is_busy(self, seat: RosterSeat) -> bool  # :542
    async def select_free_seat(self, *, kind: SeatKind, tried_seats: Set[str],
                               eligible_labels: Optional[Set[str]] = None, wait: bool = False) -> Optional[RosterSeat]  # :547
    # per-seat checks :592-599 (effective_key None, view None/not available/suspended/probe_unavailable, excluded keys)
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py
class RecoveryReviewError(Exception):  # :73  __init__(self, code: str, message: str)
def _atomic_write(path: Path, data: bytes) -> None  # :110
_ATTEMPT_UID_RE  # :55
class RecoveryStore:
    def _attempt_dir(self, attempt_uid: str) -> Path  # :297
    def lock_for(self, attempt_uid: str) -> asyncio.Lock  # :303
    def _write_hold_sync(self, attempt_uid: str, record: Dict[str, Any]) -> None  # :346
    def hold_record(self, attempt_uid: str) -> Optional[Dict[str, Any]]  # :403
    async def pending_attempts(self) -> Dict[str, str]  # :737
    def _load_review_target(self, attempt_uid, execution_id) -> Tuple[Dict[str, Any], RecoverySnapshot, Path]  # :759
    def snapshot_dir(self, attempt_uid: str, digest: str) -> Path  # snapshots/<digest>
    def completed_resolution(self, attempt_uid, execution_id, worktree, task_id, res)  # :909
    def _resolve_sync(self, attempt_uid, execution_id, res, classify) -> Tuple[RecoveryReceipt, bool]  # :974 ; prior = _existing() :992
    async def transfer(self, attempt_uid, execution_id, resolution, *, base_cwd, current_ref) -> Dict[str, Any]  # :1081
    def _fail_transfer_sync(self, attempt_uid: str, code: str, cause: str) -> None  # :1138
    def _unspent_handoffs(self, execution_id, task_id, worktree) -> Iterator[Tuple[str, Dict, Path, Dict]]  # :1362
    def pending_seed(self, execution_id: str, task_id: str, worktree: str) -> Optional[Dict[str, Any]]  # :1376
    async def inventory(self) -> Dict[str, Dict[str, Any]]  # :1482
    @staticmethod
    def owned_by(record: Dict[str, Any], execution_id: str) -> bool  # :1491
    def _purge_sync(self, attempt_uid: str) -> bool  # :1569
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
class CoderFailure(Exception):  # :201  __init__(self, code: str, message: str, **details: Any)
class SddCoderEngine:
    async def begin_execution(self, feature, worktree, execution_id) -> "ExecutionPoolView"  # meta mapping :879-888
    async def _eligible_retry_labels_for_id(self, ctx, task_id, *, execution_id=None,
                                            failed_seat: Optional[RosterSeat] = None) -> Optional[Set[str]]  # :2818
    def _retry_stage_of(self, seat: RosterSeat) -> str  # :2763
    async def _escalates(self, ctx, task, seat, *, execution_id=None, target_seat=None) -> bool  # :2866
    async def _reviewed_escalation(self, ctx, task, seat, *, execution_id, pool) -> str  # :2905
    async def prepare_native(...)  # :3122 ; calls _reviewed_seat at :3153
    async def _require_cleanup_clear(self, execution_id: str, inventory=None) -> Set[str]  # :4006 ; return at :4049
    async def _pending_uids(self, task_id: str) -> List[str]  # :4541
    async def _require_no_pending_recovery(self, task_id: str) -> None  # :4545 ; filter at :4552
    async def _resolve_owned(self, ctx, task_id, execution_id, attempt_uid, resolution) -> Dict[str, Any]  # :4643
    async def _reviewed_seed(self, ctx, task, execution_id) -> Optional[Dict[str, Any]]  # :4695 (seed keys: uid, seat, decision, brief, transfer)
    async def _reviewed_route_labels(self, ctx, task_id, decision, original_seat, pool, execution_id) -> Set[str]  # :4816
    async def _reviewed_seat(self, ctx, task, seat, pool, execution_id) -> RosterSeat  # :4852 ; seat_busy at :4873
    async def cleanup(...)  # purge of released + removed holds at :4968 ; _require_cleanup_clear call at :4946
    # run_chunk: assigned[tid] = await self._reviewed_seat(ctx, planned_task, seat, pool, execution_id)  # :6858
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py
def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool  # :316
def is_cheap_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool  # :335
```

### Does NOT Exist (Anti-Hallucination)
- No `ExecutionPool.is_dispatchable` (or any public per-seat admissibility check); `is_busy` is not it.
- No `RecoveryStore.return_to_review` / `_return_to_review_sync` / `unspent_handoff_branches`.
- No `returned_digest` hold key, no `returned-*.json` file, no `"returned"` transfer state.
- No `SddCoderEngine._return_handoff_to_review` / `_recovery_meta_from_hold`.
- No way today to re-hold a released attempt; `reject_transfer` (`recovery.py:1133`) only works while the hold is held.

### Edit Sites (Blueprint Anchors)
| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | `    def is_busy(self, seat: RosterSeat) -> bool:` (insert `is_dispatchable` after this method) | `pool.py:542` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | `                    if view is None or not view.available or view.suspended or view.probe_unavailable:` (select_free_seat; use `is_dispatchable`) | `pool.py:596` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        allowed = await self._eligible_retry_labels_for_id(ctx, task_id, execution_id=execution_id)` | `engine.py:4841` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            uid for uid, other_task in (await self._recovery.pending_attempts()).items() if other_task == task_id` | `engine.py:4552` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            raise CoderFailure("seat_busy", "no eligible seat available for this reviewed decision")` (check the empty route before selecting) | `engine.py:4873` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        return {str(rec.get("branch", "")) for rec in held.values()} - {""}` | `engine.py:4049` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            if uid not in self._recovery_meta and meta.get("task_file"):` (use the extracted helper) | `engine.py:880` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `        prior = _existing()` — first occurrence, in `_resolve_sync`; insert the void check before it | `recovery.py:992` | 2 (use the one at :992) |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `    def _fail_transfer_sync(self, attempt_uid: str, code: str, cause: str) -> None:` (add `return_to_review` and its helper near it) | `recovery.py:1138` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- `decision.json` stays create-once through the `os.link` compare-and-swap. `return_to_review` never rewrites it: it
  voids it the way `_fail_transfer_sync` already does after a refused transfer, and a new decision is a new CAS.
- Only `repair` / `redispatch` carry a route, so only they can return. `adopt` / `salvage` / `reuse` seeds are routed
  like ordinary attempts and are untouched.
- Decision time never returns anything to review: refusals there stay `recovery_route_unavailable` with no receipt.
- The engine uses only `ExecutionPool`'s public API (`test_pool_encapsulation.py` greps for `pool._`).
- Disk I/O from async code goes through `asyncio.to_thread`.
- Ledger linkage: M1 ← `issue:27ef2448bf0c`, `issue:d1cfabe8459b`, `issue:93317a35e1f8`; M2 ← `issue:b3136d2e63e1`,
  `issue:d1cfabe8459b`; M3 ← `issue:b3136d2e63e1`, `issue:27ef2448bf0c`. Each task carries one
  `**Discovered-from**` line per issue.

### Known Risks / Gotchas
- `engine.py` is edited by M1 and M3 and is shared by four live sdd-workers through the MCP server in the main checkout:
  nothing changes for them until the merge and a server restart. Tasks run sequentially.
- The cheap-ladder change re-routes a cheap-held reviewed redispatch to plain when strong models are also set (today:
  strong). Intended; it matches the automatic ladder.
- Cleanup now keeps more: the source of an unspent handoff stays in `kept` until it is seeded. No existing test asserts
  its removal (checked: the `report.removed` assertions in `test_engine_plan_merge.py` concern native reservations).
- `_return_handoff_to_review` runs inside `run_chunk`'s assignment loop; it must raise before any seat is reserved for
  that task (it does: `_reviewed_seat` runs before admission).

### External Dependencies
None.

### Known Shortcuts
- An unspent handoff's source is kept until seeded; if the execution ends first it stays on disk like any kept branch
  (`/remove-worktree` handles it).

## Worktree Strategy
- **Isolation**: one feature worktree (`feat-FEAT-1055-sdd-coder-engine-fixes-7`) off `origin/dev`; the sdd-coder
  engine gives each task its own sub-worktree inside it.
- **Module dependency graph**: M3 → M1 (`_reviewed_seat` returns to review when M1's `_reviewed_route_labels` comes
  back empty for an undispatchable seat, and its test suspends a seat, which only M1 turns into an empty route);
  M3 → M2 (`_return_handoff_to_review` calls M2's `RecoveryStore.return_to_review`, and `_require_cleanup_clear`
  calls M2's `unspent_handoff_branches`). No edge between M1 and M2.
- **Shared files**: `engine.py` (M1, M3) and `tests/.../test_delivery_recovery.py` (M1, M2, M3), so their tasks are
  serialized M1 → M2 → M3 through `depends_on`.
- **Exclusive resources**: none (no lockfile, migration or native rebuild).
- **Cross-feature dependencies**: none. FEAT-1047 (`dd1f4bafdd`) and FEAT-1050 (`548a164d2d`) are already on `dev`.

## Decisions

```yaml
schema_version: 1
document_id: sdd-coder-engine-fixes-7
entries:
  - id: reviewed-route-counts-dispatchable-seats
    statement: A reviewed repair or redispatch is accepted and dispatched only through seats returned by _reviewed_route_labels, which returns only seats the execution pool can admit; a busy seat counts.
    relation: requires
    about: [dev-loop]
    targets:
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat
    contradicts: []
    supersedes: []
    rationale: issue:27ef2448bf0c and issue:d1cfabe8459b are the same class, a decision-time route check that does not match what dispatch accepts; one predicate used at both points closes the class instead of patching each route.
    rejected_alternatives:
      - a separate admissibility check in _resolve_owned only (dispatch would still diverge)
  - id: plain-seat-repair-stays-available
    statement: A reviewed repair of a standard task may run on the plain seat that held it even when complexity.strong_models is set, and redispatch keeps requiring repair_unsuitable.
    relation: constrains
    about: [dev-loop]
    targets:
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._resolve_sync
    contradicts: []
    supersedes: []
    rationale: Option (a) of issue:2bf593dceab5 / issue:b3136d2e63e1, already shipped by 446e16489b; confirmed here so the justification rule stays meaningful (repair is available, so a redispatch must say why it is unsuitable).
    rejected_alternatives:
      - (b) refuse repair whenever strong models are set and stop requiring repair_unsuitable
  - id: reviewed-redispatch-follows-ladder
    statement: A reviewed redispatch of a standard task held on a cheap or plain seat targets the next rung the automatic retry ladder uses from that seat.
    relation: constrains
    about: [dev-loop]
    targets:
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels
    contradicts: []
    supersedes: []
    rationale: The held seat is known at review time, so the legacy strong-only fallback for an unknown failed seat does not apply; admission (_reviewed_escalation) already follows the ladder.
    rejected_alternatives:
      - keep strong-only for every reviewed redispatch under a cheap policy
  - id: undispatchable-handoff-returns-to-review
    statement: A recorded repair or redispatch that can no longer dispatch is returned to review by re-holding its attempt and voiding its receipt as a refused transfer does; it is never re-routed silently and decision.json is never rewritten in place.
    relation: requires
    about: [dev-loop]
    targets:
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._fail_transfer_sync
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat
    contradicts: []
    supersedes: []
    rationale: Option (c) of issue:b3136d2e63e1 in the form the store already uses for a refused transfer; keeps review owner-bound and lossless, and keeps the task inside its execution instead of forcing coder_end_execution.
    rejected_alternatives:
      - (b) only, refuse at decision time and report recovery_route_unavailable at dispatch, leaving coder_end_execution as the only exit
      - a supersede that overwrites decision.json in place (breaks the create-once receipt)
      - an automatic fallback to another route (overrides the reviewer)
  - id: unspent-handoff-source-retained
    statement: coder_cleanup keeps the branch and sub-worktree of a released reviewed handoff until the handoff is seeded, so its snapshot is never purged while it can still return to review.
    relation: requires
    about: [dev-loop]
    targets:
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_cleanup_clear
      - sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._purge_sync
    contradicts: []
    supersedes: []
    rationale: The worker cleans up after every chunk, which today purges the snapshot of a not yet seeded handoff; without the snapshot a returned handoff cannot be reviewed again.
    rejected_alternatives:
      - a purge guard in _purge_sync plus a deferred purge at seed time (two retention paths instead of one)
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:980db3196827d3b62bccb62228d93b99da66de3be587f2697202d80da9577cc0 evaluation_digest=sha256:0c6672422b385f38d3f75989c97a45f806fe8c86ba9aee9c2df9143bd37094db rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:sdd-coder-engine-fixes-7#reviewed-route-counts-dispatchable-seats@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.resolve_recovery, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:sdd-coder-engine-fixes-7#reviewed-redispatch-follows-ladder@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.resolve_recovery, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:sdd-coder-engine-fixes-7#undispatchable-handoff-returns-to-review@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat impacts 113 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_run_chunk, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py#test_native_and_logical_authorities, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py#test_run_chunk_settles_handle_when_runner_beats_registration, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_brief_index_resolution.py#test_engine_delivery_report_reads_brief_index, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_complex_task_blocked_without_strong_models, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_complex_task_routes_to_strong_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_native_preparation_respects_complexity, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_retry_uses_different_strong_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_unknown_task_routes_to_strong_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#_fail_engine, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_capture_failure_never_retries_or_deletes, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_contract_admission, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_delivery_report_exposes_recovery_metrics, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_end_execution_cannot_abandon_unresolved_work, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_feedback_refused_for_non_defect_recovery_cause, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_native_repair_seeds_fresh_worktree, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_pending_review_blocks_replacement_and_is_surfaced, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_recovery_held_diagnostic_names_sibling_attempts, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_recovery_matrix_failed_handoff_then_selective_transfer, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_rejected_dirty_attempt_is_held_not_retried_and_survives_cleanup, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_resolution_replay_and_dispatch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_reviewed_decision_refused_when_budget_spent, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_reviewed_route_unavailable_is_refused_at_decision, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_verified_empty_failure_still_retries, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestAttemptIdentity.test_uid_unique_across_jobs, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_all_native_remainder_hands_off_instead_of_blocking, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_fidelity_violation_escalates_standard_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_no_eligible_retry_seat_reports_complex_model_unavailable, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_no_eligible_seat_of_any_kind_is_unchanged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_pool_based_retry_never_selects_native_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_prepare_native_refuses_standard_on_strong_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_retry_labels_escalate_standard_to_strong_seats, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_reviewed_handoff_of_held_strong_attempt_dispatches, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_run_attempt_refuses_standard_on_strong_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_standard_failure_escalates_to_strong_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_standard_failure_has_no_native_handoff, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_weak_seat_never_dispatches_restricted_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestCooldownStartsAtFailureObservation.test_cooldown_from_observation_time, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestModelAliasesAndParallelAdmission.test_parallel_admission_different_seats, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestOutcomeEvents.test_both_attempts_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestOutcomeEvents.test_conflict_then_remerge_increments_seq, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestOutcomeEvents.test_failed_then_merged_per_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestRetryUsesOnlyHealthyFreeModel.test_exhausted_pool_returns_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestRetryUsesOnlyHealthyFreeModel.test_retry_skips_suspended_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestStalePlanAdmitsNothing.test_stale_plan_rejected, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#_begin_cancellable, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_blocked_delivery_preserves_response_across_retry, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancel_after_completed_telemetry_still_records_cancellation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancel_after_dispatch_keeps_attempt_record, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancelled_attempt_writes_telemetry_row, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancelled_escalated_attempt_keeps_escalated_from, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancelled_retry_keeps_earlier_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_applies_seat_effort_to_profile, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_attempt_cwd_is_task_branch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_both_attempts_fail_yields_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_briefing_both_seats, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_feedback_unchanged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_forces_sdd_coder_subagent, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_merges_serialised_across_jobs, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_retry_on_other_seat_then_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_merges_clean_branches, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_rejects_native_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_rejects_running_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_returns_before_dispatch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_writes_attempt_context, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_job_cancel_mid_dispatch_releases_pool_reservation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_plan_then_dispatch_uses_consistent_seat_assignment, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_prepare_native_carries_seat_effort, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_prepare_native_writes_attempt_context, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_cancelled_mid_dispatch_is_recorded, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_keeps_attempt_one_without_leftovers, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_skips_a_leftover_attempt_branch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_turns_banned_import_into_attempt_error, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_task_empty_delivery_retries_on_another_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_task_empty_delivery_twice_is_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_whole_job_cancel_leaves_no_cancelled_attempts, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_cleanup_cannot_cross_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_cleanup_keeps_native_task_until_merged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_forwards_execution_id_when_branch_lookup_misses, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_never_reports_merged_when_nothing_landed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_refuses_empty_delivery, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_native_prepare_then_merge, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_busy_names_what_is_still_in_flight, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_qualified_attempt_branch_names, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_failed_native_prepare_does_not_hold_the_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_native_report_is_attempt_bound, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_prepare_native_blocks_restricted_task_without_configured_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_run_chunk_blocks_stale_assessment_without_worktree, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_suspension_does_not_settle_native, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_usage_attribution.py#test_attempt_produces_attributed_durable_row, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_usage_attribution.py#test_telemetry_disabled_registers_no_sink, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#TestGateBookkeepingIsBounded.test_execution_attempt_stays_known_until_the_execution_ends, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#_run_one, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#test_prepare_native_carries_previous_red_verdict, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#test_red_after_same_seat_repair_escalates, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_real_wrapped_timeout_suspends_and_holds_across_chunks, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_full_chunk_merges_and_runs_concurrently, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_partial_completion_and_orphans, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_uncommitted_declared_work_is_extracted_and_merged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_undeclared_leftover_is_a_fidelity_violation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_concurrent_duplicate_prepare_native_shares_one_worktree, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_foreign_or_conflicting_identity, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_observation_does_not_settle_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_prepare_native_on_a_busy_seat_fails_with_seat_busy, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_telemetry_failure_is_reported, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py#test_concurrent_executions_and_crash, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py#_merged_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_suspension_attribution.py#test_new_execution_inherits_attribution_from_durable_history, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_suspension_attribution.py#test_plan_carries_suspension_summary_after_suspension, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_task_tier_end_to_end.py#test_task_tier_end_to_end_pytest
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:sdd-coder-engine-fixes-7#reviewed-route-counts-dispatchable-seats@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat impacts 10 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_native_retry_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_retry_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_run_attempt_never_receives_a_native_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py#test_select_free_seat_mcp_waits_for_release, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py#test_select_free_seat_native_never_waits, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py#test_select_free_seat_returns_none_when_nothing_to_wait_for
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:sdd-coder-engine-fixes-7#reviewed-redispatch-follows-ladder@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id impacts 7 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_eligible_retry_labels_fails_closed_on_missing_assessment, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_retry_labels_escalate_standard_to_strong_seats
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:sdd-coder-engine-fixes-7#plain-seat-repair-stays-available@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.resolve_recovery, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:sdd-coder-engine-fixes-7#unspent-handoff-source-retained@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_cleanup_clear; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_cleanup_clear impacts 26 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.cleanup, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.end_execution, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_cleanup, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_end_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py#test_cleanup_and_end_execution_block_unknown, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_capture_failure_never_retries_or_deletes, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_cleanup_hold_survives_both_flags_and_restart, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_end_execution_cannot_abandon_unresolved_work, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_rejected_dirty_attempt_is_held_not_retried_and_survives_cleanup, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_unknown_state_blocks_cleanup_before_any_mutation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_merges_clean_branches, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_cleanup_cannot_cross_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_cleanup_keeps_native_task_until_merged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_forwards_execution_id_when_branch_lookup_misses, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_busy_names_what_is_still_in_flight, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_qualified_attempt_branch_names, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_failed_native_prepare_does_not_hold_the_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_plan_cache_is_execution_private, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_suspension_does_not_settle_native, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#TestGateBookkeepingIsBounded.test_execution_attempt_stays_known_until_the_execution_ends, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_close_then_new_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_persistence_failure_is_explicit, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py#test_concurrent_executions_and_crash, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_outstanding_jobs.py#test_end_execution_busy_while_job_running, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_outstanding_jobs.py#test_end_execution_reclose_with_native_reservation_does_not_raise, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_outstanding_jobs.py#test_settlement_artifact_after_done_job_has_no_outstanding_ids

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: ledger-fix, recovery, routing, sdd-coder
- Targets resolved: 8/8
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 8,
    "targets_total": 8,
    "unmapped_tags": [
      "ledger-fix",
      "recovery",
      "routing",
      "sdd-coder"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:0c6672422b385f38d3f75989c97a45f806fe8c86ba9aee9c2df9143bd37094db",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:2d1dd013c51319f30d44afd8f736c7bd8fb60c3c99f471728b05420c2189818b",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.resolve_recovery, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk",
      "participants": [
        {
          "decision_id": "adr:spec:sdd-coder-engine-fixes-7#reviewed-route-counts-dispatchable-seats",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:40bbd5d93b72b4cef86e168283e0b8274fdcfbaefd8a9176fe335a590ea757ce",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.resolve_recovery, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk",
      "participants": [
        {
          "decision_id": "adr:spec:sdd-coder-engine-fixes-7#reviewed-redispatch-follows-ladder",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:5dacb75ca37812349d42d2591fbc04296061897f49ed94b83b6b883103bde14c",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat impacts 113 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_run_chunk, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py#test_native_and_logical_authorities, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py#test_run_chunk_settles_handle_when_runner_beats_registration, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_brief_index_resolution.py#test_engine_delivery_report_reads_brief_index, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_complex_task_blocked_without_strong_models, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_complex_task_routes_to_strong_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_native_preparation_respects_complexity, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_retry_uses_different_strong_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_unknown_task_routes_to_strong_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#_fail_engine, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_capture_failure_never_retries_or_deletes, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_contract_admission, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_delivery_report_exposes_recovery_metrics, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_end_execution_cannot_abandon_unresolved_work, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_feedback_refused_for_non_defect_recovery_cause, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_native_repair_seeds_fresh_worktree, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_pending_review_blocks_replacement_and_is_surfaced, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_recovery_held_diagnostic_names_sibling_attempts, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_recovery_matrix_failed_handoff_then_selective_transfer, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_rejected_dirty_attempt_is_held_not_retried_and_survives_cleanup, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_resolution_replay_and_dispatch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_reviewed_decision_refused_when_budget_spent, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_reviewed_route_unavailable_is_refused_at_decision, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_verified_empty_failure_still_retries, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestAttemptIdentity.test_uid_unique_across_jobs, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_all_native_remainder_hands_off_instead_of_blocking, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_fidelity_violation_escalates_standard_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_no_eligible_retry_seat_reports_complex_model_unavailable, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_no_eligible_seat_of_any_kind_is_unchanged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_pool_based_retry_never_selects_native_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_prepare_native_refuses_standard_on_strong_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_retry_labels_escalate_standard_to_strong_seats, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_reviewed_handoff_of_held_strong_attempt_dispatches, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_run_attempt_refuses_standard_on_strong_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_standard_failure_escalates_to_strong_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_standard_failure_has_no_native_handoff, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_weak_seat_never_dispatches_restricted_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestCooldownStartsAtFailureObservation.test_cooldown_from_observation_time, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestModelAliasesAndParallelAdmission.test_parallel_admission_different_seats, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestOutcomeEvents.test_both_attempts_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestOutcomeEvents.test_conflict_then_remerge_increments_seq, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestOutcomeEvents.test_failed_then_merged_per_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestRetryUsesOnlyHealthyFreeModel.test_exhausted_pool_returns_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestRetryUsesOnlyHealthyFreeModel.test_retry_skips_suspended_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestStalePlanAdmitsNothing.test_stale_plan_rejected, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#_begin_cancellable, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_blocked_delivery_preserves_response_across_retry, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancel_after_completed_telemetry_still_records_cancellation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancel_after_dispatch_keeps_attempt_record, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancelled_attempt_writes_telemetry_row, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancelled_escalated_attempt_keeps_escalated_from, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_cancelled_retry_keeps_earlier_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_applies_seat_effort_to_profile, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_attempt_cwd_is_task_branch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_both_attempts_fail_yields_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_briefing_both_seats, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_feedback_unchanged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_forces_sdd_coder_subagent, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_merges_serialised_across_jobs, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_retry_on_other_seat_then_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_merges_clean_branches, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_rejects_native_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_rejects_running_task, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_returns_before_dispatch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_writes_attempt_context, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_job_cancel_mid_dispatch_releases_pool_reservation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_plan_then_dispatch_uses_consistent_seat_assignment, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_prepare_native_carries_seat_effort, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_prepare_native_writes_attempt_context, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_cancelled_mid_dispatch_is_recorded, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_keeps_attempt_one_without_leftovers, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_skips_a_leftover_attempt_branch, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_attempt_turns_banned_import_into_attempt_error, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_task_empty_delivery_retries_on_another_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_run_task_empty_delivery_twice_is_failed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_whole_job_cancel_leaves_no_cancelled_attempts, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_cleanup_cannot_cross_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_cleanup_keeps_native_task_until_merged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_forwards_execution_id_when_branch_lookup_misses, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_never_reports_merged_when_nothing_landed, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_refuses_empty_delivery, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_native_prepare_then_merge, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_busy_names_what_is_still_in_flight, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_qualified_attempt_branch_names, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_failed_native_prepare_does_not_hold_the_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_native_report_is_attempt_bound, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_prepare_native_blocks_restricted_task_without_configured_model, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_run_chunk_blocks_stale_assessment_without_worktree, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_suspension_does_not_settle_native, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_usage_attribution.py#test_attempt_produces_attributed_durable_row, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_usage_attribution.py#test_telemetry_disabled_registers_no_sink, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#TestGateBookkeepingIsBounded.test_execution_attempt_stays_known_until_the_execution_ends, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#_run_one, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#test_prepare_native_carries_previous_red_verdict, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#test_red_after_same_seat_repair_escalates, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_real_wrapped_timeout_suspends_and_holds_across_chunks, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_full_chunk_merges_and_runs_concurrently, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_partial_completion_and_orphans, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_uncommitted_declared_work_is_extracted_and_merged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_integration_chunk.py#test_undeclared_leftover_is_a_fidelity_violation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_concurrent_duplicate_prepare_native_shares_one_worktree, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_foreign_or_conflicting_identity, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_observation_does_not_settle_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_prepare_native_on_a_busy_seat_fails_with_seat_busy, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_telemetry_failure_is_reported, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py#test_concurrent_executions_and_crash, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py#_merged_attempt, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_suspension_attribution.py#test_new_execution_inherits_attribution_from_durable_history, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_suspension_attribution.py#test_plan_carries_suspension_summary_after_suspension, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_task_tier_end_to_end.py#test_task_tier_end_to_end_pytest",
      "participants": [
        {
          "decision_id": "adr:spec:sdd-coder-engine-fixes-7#undispatchable-handoff-returns-to-review",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:6a99a1cfeb0543a3b21468b0dbe1a385a771d6827de50489b60125b4ec3eb131",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat impacts 10 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_native_retry_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_retry_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_run_attempt_never_receives_a_native_seat, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py#test_select_free_seat_mcp_waits_for_release, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py#test_select_free_seat_native_never_waits, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py#test_select_free_seat_returns_none_when_nothing_to_wait_for",
      "participants": [
        {
          "decision_id": "adr:spec:sdd-coder-engine-fixes-7#reviewed-route-counts-dispatchable-seats",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:b2bf84d4420ce54537ba2b5b86fc4e46b15bd46d38b74b687fe171b5cc076609",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id impacts 7 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_eligible_retry_labels_fails_closed_on_missing_assessment, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_retry_labels_escalate_standard_to_strong_seats",
      "participants": [
        {
          "decision_id": "adr:spec:sdd-coder-engine-fixes-7#reviewed-redispatch-follows-ladder",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:cfbb221deb0855c954708347f86ec140b5b7e74b03771e660bb69a30d3bc0d2e",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.resolve_recovery, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk",
      "participants": [
        {
          "decision_id": "adr:spec:sdd-coder-engine-fixes-7#plain-seat-repair-stays-available",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:ea76723576282b10e754e61ed04a07b04b441480c1b1eb6d2448d48034e22746",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_cleanup_clear impacts 26 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.cleanup, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.end_execution, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_cleanup, sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_end_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py#test_cleanup_and_end_execution_block_unknown, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_capture_failure_never_retries_or_deletes, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_cleanup_hold_survives_both_flags_and_restart, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_end_execution_cannot_abandon_unresolved_work, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_rejected_dirty_attempt_is_held_not_retried_and_survives_cleanup, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py#test_unknown_state_blocks_cleanup_before_any_mutation, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_run_chunk_merges_clean_branches, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_cleanup_cannot_cross_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_cleanup_keeps_native_task_until_merged, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_merge_forwards_execution_id_when_branch_lookup_misses, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_busy_names_what_is_still_in_flight, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_execution_qualified_attempt_branch_names, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_failed_native_prepare_does_not_hold_the_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_plan_cache_is_execution_private, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_suspension_does_not_settle_native, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#TestGateBookkeepingIsBounded.test_execution_attempt_stays_known_until_the_execution_ends, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_close_then_new_execution, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_persistence_failure_is_explicit, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py#test_concurrent_executions_and_crash, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_outstanding_jobs.py#test_end_execution_busy_while_job_running, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_outstanding_jobs.py#test_end_execution_reclose_with_native_reservation_does_not_raise, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_outstanding_jobs.py#test_settlement_artifact_after_done_job_has_no_outstanding_ids",
      "participants": [
        {
          "decision_id": "adr:spec:sdd-coder-engine-fixes-7#unspent-handoff-source-retained",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_cleanup_clear"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:980db3196827d3b62bccb62228d93b99da66de3be587f2697202d80da9577cc0",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:f94e9724a35cfb6b7cf679a0bb2fb9bbfce609d9c7f9c74aacadc3e1e8049fcf",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions
- None blocking. Taken non-interactively by /sdd-fix and to be confirmed by the owner: the reviewed-repair decision is
  option (a) (shipped) plus (c) as "return to review" (`undispatchable-handoff-returns-to-review`); the reviewed
  redispatch follows the ladder; cleanup keeps an unspent handoff's source. If the owner rejects (c), drop M2 and M3
  (the tasks after M1) and keep M1: the only remaining exit is then `coder_end_execution`.

## 9. Design Research Cross-Check
Skipped: /sdd-fix delegated authoring (ledger fix; no exploration document). Triage evidence: scratch proofs
`test_p1`-`test_p8` against origin/dev code, and the repo tests named in §1.

## 10. Documentation
- **Policy**: `none`. Internal engine behaviour; no MCP tool signature changes; the new messages name the tools to call.

## Revision History
| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | /sdd-fix (agent:sdd-fix:69060af3) | Initial spec from `fixgroup:b3d88ddef3bd` |
| 0.2 | 2026-12-19 | /sdd-fix (agent:sdd-fix:69060af3) | M2: the `_resolve_sync` void check keeps `review.json` (deleting it would discard the reviewer's fresh report); an idempotent `return_to_review` retry finishes an interrupted return |
