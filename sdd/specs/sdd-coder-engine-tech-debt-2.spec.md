---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, recovery, cancellation, roster, ledger-fix]
docs:
  policy: none
---

# Feature Specification: sdd-coder engine tech debt 2 (recovery handoffs, AC5/AC8 rules, cancellation safety, roster cleanups)

**Feature ID**: FEAT-1050
**Date**: 2026-12-19
**Author**: /sdd-fix (agent:sdd-fix:0ec84918)
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:fef87537cbce` (primary), `issue:e0e44a83333f`, `issue:a2ee0b8a04e4`, `issue:6ceb9b54b06f`, `issue:61dfc273a2c6`, `issue:18cc0239f9a7`, `issue:f7e5ddb6f88b`, `issue:b202be190a8b`, `issue:b55431ca18d5`, `issue:0af9c12f991c`, `issue:262bbf38df9f`, `issue:506c047f5955`, `issue:882cc020e330`, `issue:ccabb38def33`, `issue:bb48e32ffe15`

> Ledger-driven fix. Drains the `/sdd-fix` group `fixgroup:6d3b2c565ec3` (planner v2, lane `sdd` because
> `max_severity` is `major`; no open parent spec). The issue bodies are the requirement, checked against
> `origin/dev` @ `fa8b022ce9`. Two group issues were already fixed by `f201d0f812` (FEAT-1039, PR #2419) and were
> closed on that commit before this spec: `issue:79c39d3ee9ea` (replay after release) and `issue:32ebbc693683` (cleanup
> `recovery_pending`). Two red tests found during research were filed and claimed into this spec:
> `issue:9d83f951bdc6`, `issue:bb48e32ffe15`. `issue:9d83f951bdc6` turned out to be fixed already by `ae9a1240e1`
> (the test passes on dev) and was closed on that commit during `/sdd-task` (rev 0.3). The owner chose the design of the four design-level issues
> (a2ee0b8a04e4, 262bbf38df9f, 506c047f5955, e0e44a83333f) and "no withdraw marker" for fef87537cbce on 2026-12-19.

---

## 1. Motivation & Business Requirements

### Problem Statement

All paths below are under `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/` unless stated otherwise.

**A. Two reviewed handoffs for one task deadlock dispatch (`issue:fef87537cbce`, major).** A same-seat repair
(`_repair_on_same_seat`, `engine.py:5433`) leaves two captured, held attempts for one task. Three defects combine:
1. The `recovery_held` diagnostic (`engine.py:5622`) names only the last attempt, and
   `_require_no_pending_recovery` (`engine.py:4055`) raises for the FIRST pending uid only, so the reviewer
   learns about the second attempt one `coder_run_chunk` later, after deciding the first.
2. `RecoveryStore._resolve_sync` (`recovery.py:904`) records a non-discard decision for an attempt without
   checking its siblings, so both attempts can get a `repair` handoff.
3. `RecoveryStore.pending_seed` (`recovery.py:1253`) then raises `recovery_stale` ("ambiguous or unverifiable
   recovery handoff") on the second released, non-discard, unseeded handoff, and `completed_resolution`
   (`recovery.py:841`) refuses any change of a stored decision (`recovery_conflict`). No tool call can unblock the
   execution. Observed in BRIEF-experience-generations (execution `da1da08e-...`).

**B. FEAT-1039 AC5 is only partly enforced (`issue:e0e44a83333f`, major).** `f201d0f812` added the five decisions
(`RecoveryDecision`, `models.py:567`) and routing in `_reviewed_seat` (`engine.py:4192`). Still missing: nothing
enforces "repair before redispatch" or records why repair was unsuitable; `salvage` behaves exactly like the legacy
`reuse` and documents no remaining work; and nothing checks the seat route or the attempt budget when the decision is
recorded. A decision whose route cannot run is only discovered at the next dispatch (`seat_busy` from `_reviewed_seat`), and
an attempt number past `_MAX_ATTEMPT_NUMBER` (`engine.py:201`) only fails inside `_free_attempt` (`engine.py:2530`).

**C. FEAT-1039 AC8 recovery metrics are dead code (`issue:a2ee0b8a04e4`, major).** `RecoveryStore.metrics()`
(`recovery.py:1521`) has no caller outside tests: no tool exposes it, and `record_feedback` (`engine.py:3029`)
records model feedback for an attempt whose recovery cause is `invalid_contract` or `infrastructure`
(`_recovery_cause`, `engine.py:3523`), against the stated intent that only a verified implementation defect drives
model feedback.

**D. `recovery.py` hardening (`issue:6ceb9b54b06f`, minor).** (1) `_unsafe_reason` (`recovery.py:1151`) does not
reject a leading `:`, so seat-controlled paths reach `git diff -- <paths>` and `git ls-files -- <declared>` as pathspec
magic; (2) the module docstring promises outside-root symlinks are excluded, but every symlink is stored as a blob and the
snapshot reports `complete=True`; (3) `os.lstat` / `os.readlink` run on the event loop in the capture loop and in
the inventory scan; (4) `_patch_sections` / `_patch_section` do not decode git's C-quoted paths, so a non-ASCII file can
never be transferred; (5) `_materialize` treats any `git show` failure as a new file, hiding a bad `base_ref`;
(6) a discard writes `decision.json` before releasing the hold (safe: an identical replay retries the release).

**E. Cancellation leaks (`issue:61dfc273a2c6`, `issue:18cc0239f9a7`, `issue:f7e5ddb6f88b`, `issue:b202be190a8b`, minor).**
FEAT-974 guarded only the dispatch `try` of `_run_attempt` (`engine.py:4592`):
- a cancel between `pool.admit` (`engine.py:4665`) and the dispatch `try` (the declared-files reads, `4699-4709`) leaks
  the seat reservation, and every later `admit` on that model key waits forever;
- a cancel after the dispatch `try` (pool release `4943`, sink write `4958-4976`, and in `_run_task_attempts` the
  delivery check, consolidation and recovery settlement) loses the attempt record: `run_chunk`'s `runner()`
  (`engine.py:5947-5960`) builds `attempts=[]` or only `[_latest_attempt]`;
- cancelling a retry or repair attempt drops the earlier attempt from the `TaskResult`;
- `_settle_cancelled_attempt` (`engine.py:4981`) awaits `pool.release` before storing the record, keeps no
  reference to the shielded task, and awaits the sink with no timeout; there are no raising-sink, hung-sink or
  double-cancel tests.

**F. Roster cleanups (`issue:b55431ca18d5`, `issue:0af9c12f991c`, `issue:262bbf38df9f`).**
`ChunkAssigner.assign` (`roster.py:360`) re-implements the exclusive/parallel split (`roster.py:393-395`) that
`task_scheduler.partition_wave` / `is_exclusive_batch` own (FEAT-560 AC-3; lost in merge `a157228617`; the
0af9c12f991c comment it describes is already gone). `eligible_seats_for_tier` (`roster.py:318`) and
`RosterConfig.expert_tier_seats` (`models.py:363`) have no production caller. (`test_shipped_template_strong_plain_split`,
filed as red, already passes on dev since `ae9a1240e1`; `issue:9d83f951bdc6` is closed.)

**G. A nova seat is "available" when its endpoint does not serve the model (`issue:506c047f5955`, minor).**
`RosterProbe._probe_one` (`roster.py:77`) checks only the key rules; the engine builds the probe without a smoke
function (`engine.py:609`), so an unserved model id (HTTP 404 on every dispatch in the FEAT-987 run) is planned onto.

**H. Retry/escalation wording and the fidelity escalation red (`issue:882cc020e330`, `issue:ccabb38def33`, `issue:bb48e32ffe15`).**
Docstrings of `_select_native_retry_seat` (`engine.py:5366-5367`), `_select_retry_seat` (`5399-5400`), `eligible_seats`
(`roster.py:293-299`) and the comment at `engine.py:5631-5633` describe the pre-FEAT-987/1040 rule. When a standard task has
spent the strong escalation set, `_run_task_attempts` (`engine.py:5705`) appends `standard_seat_unavailable`, which
means "no plain seat" (FEAT-987). `test_fidelity_violation_escalates_standard_task` is red on dev: FEAT-1039's
`_settle_unaccepted` holds a fidelity-violating attempt that left work, so the FEAT-1040 escalation never runs.

### Goals
1. A task can never reach two reviewed non-discard handoffs; the reviewer sees every pending attempt of a task at once.
2. AC5 rules are enforced when a decision is recorded, without breaking replay of receipts recorded before this change.
3. Recovery metrics are exposed, and model feedback is refused for an attempt whose recovery cause is not a defect.
4. `recovery.py` path, symlink, blocking-call, quoting and base-ref handling match its documented contract.
5. A cancelled attempt never leaks a seat reservation, never loses its record or an earlier attempt's record, and its
   settlement is bounded in time.
6. Roster code has one owner per rule, no dead API, and a green template test.
7. A nova seat whose model the endpoint does not serve is unavailable at plan time.
8. Diagnostics and docstrings state the current routing rule; the fidelity-escalation test and code agree.
9. Host and packaged worker guidance describe the new recovery and routing behaviour.

### Non-Goals (explicitly out of scope)
- A "withdraw" marker for an already deadlocked execution (owner decision, 2026-12-19). Workaround for an execution
  stuck before this fix: `coder_end_execution`, then a new execution.
- Recovery capture on cancellation (a cancelled attempt's hold stays `held` without a snapshot; fail-closed). Filed
  separately as a follow-up ledger issue.
- Whole-job cancellation in `JobTable._run` (`issue:224eae1fc68d`, another group).
- The nova probe key mismatch (`issue:687f186ac426`, unclaimed). M8's smoke uses the dispatcher's own key resolution,
  which is compatible with either fix of that issue.
- A `CleanupReport.recovery_pending` field (32ebbc693683 closed as fixed: cleanup raises `recovery_pending`).
- Wiring an expert tier into planning (262bbf38df9f: removal chosen instead).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:52afaec2294080168ecda6f3dd1d4fb8c73111adfe93fb69680216032d4a3b3c evaluation_digest=sha256:cbf18566d806c8e9d716a65865c1610dc177c74e630c9f1054a805d1f0aa0559 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — One handoff per task, all pending attempts visible (A).**
- `_require_no_pending_recovery(task_id)` collects every pending uid of the task (sorted) and raises ONE
  `CoderFailure("recovery_review_required", <message naming all>, attempt_uid=<first>, attempt_uids=[...])`.
- The `recovery_held` diagnostic names every pending attempt of the task (the held `rec.attempt_uid` plus siblings from
  `self._recovery.pending_attempts()`) and says that at most one of them may hand off work. `TaskResult.attempt_uid`
  keeps its current value.
- `RecoveryStore._resolve_sync`, AFTER the existing replay check (`prior`) and before writing anything: for a
  non-discard decision, raise `RecoveryReviewError("recovery_conflict", ...)` when another attempt of the same owner
  execution, `task_id` and `meta.feature_worktree` has a stored non-discard `decision.json` that is `pending_transfer`,
  or released without `seeded.json`. The message names that attempt and says to discard this one.
- `SddCoderEngine.resolve_recovery` already serializes through `self._resolution_locks` (`engine.py:740`, `:4146`),
  keyed by `attempt_uid`. Re-key that lock by `(execution_id, task_id)` so two sibling resolutions of one task cannot
  both pass the check (sibling attempts use different keys today); same-attempt retries stay serialized.
- `pending_seed` keeps its fail-closed raise for an ambiguous inventory (only reachable for state recorded before
  this fix), and its message names both attempt uids.

**M2 — AC5 rules at decision time (B).** `RecoveryResolution` gains `repair_unsuitable: str = ""` and
`remaining_work: str = ""` (stripped, max 2000/4000). All rule checks run in `_resolve_sync` after the replay check
(never as Pydantic validators), so a payload stored before this change replays unchanged:
- `redispatch` requires a non-empty `repair_unsuitable` (min 3 chars after strip) → else `recovery_review_required`.
- `salvage` and the legacy `reuse` require a non-empty `remaining_work` (min 3 chars after strip) → else
  `recovery_review_required`. Each omitted path is already documented: every `RecoveryPathDisposition.reason` is
  required (min 3 chars).
- Payload digest and stored review evidence use ONE helper, `res.model_dump(mode="json", exclude_defaults=True)`, everywhere
  the resolution is hashed or stored (`_resolve_sync`, `completed_resolution`, and any other `model_dump` of a
  resolution in `recovery.py` / `engine.py`). Today no field of `RecoveryResolution` or `RecoveryPathDisposition` has
  a default, so the digest of every pre-change payload is unchanged.
- `RecoveryStore` gains `hold_record(attempt_uid) -> Optional[Dict[str, Any]]` (sync; in-memory `_held` first, else
  the durable `hold.json`; `None` when unknown). It supplies the original `meta.seat_label` after a restart.
- In `_resolve_owned`, after the replay check and before `self._recovery.resolve`:
  - **route** (`repair` / `redispatch` only): compute the reviewed route labels with the same rule `_reviewed_seat`
    uses (extract it into one helper used by both; `_eligible_retry_labels` reads only `task.task_id`, so give it an
    id-based twin that the PlannedTask form delegates to): `repair` → the hold's original `seat_label`; `redispatch` → every other pool seat; both filtered by
    `_eligible_retry_labels`, except that a `repair` of a `standard` task may return to its plain seat (review
    amendment), and limited to the kind (MCP or native) the plan dispatches the task on. An empty set (or no execution pool) → `CoderFailure("recovery_route_unavailable", ...)`.
    A busy seat is NOT a refusal (only eligibility counts).
  - **budget** (every non-discard decision, since each seeds a new attempt): when every attempt number
    `1.._MAX_ATTEMPT_NUMBER` is taken for the task and execution → `CoderFailure("recovery_budget_exhausted", ...)`.
    Extract `_free_attempt`'s local `taken()` rule into `_taken_attempt_numbers(ctx, task_id, execution_id) -> Set[int]`
    used by both (`_free_attempt` behaviour unchanged).
- `ERROR_CODES` (`models.py:51`) gains `recovery_route_unavailable` and `recovery_budget_exhausted`.

**M3 — Metrics exposed, feedback gated (C).** `delivery_report` (`engine.py:1980`) adds
`"recovery_metrics": await self._recovery.metrics()` to its returned dict (a metrics failure is logged and reported as
`{"status": "unknown"}`, never raised). `RecoveryStore` gains `hold_cause(attempt_uid) -> Optional[str]` (the `cause` of `hold_record(attempt_uid)`, M2;
`None` when the attempt has no hold or no cause). `record_feedback`, after its existing
attribution check, raises `CoderFailure("feedback_ineligible", ...)` when the cause is present and not
`implementation_defect`; an attempt without a hold keeps today's behaviour. `ERROR_CODES` gains `feedback_ineligible`.
Suspension is unchanged (already skipped for validation reds and fidelity failures; invalid contracts never reach a seat).

**M4 — recovery.py hardening (D).** (1) `_unsafe_reason` rejects a path starting with `:`; the base-drift
`git diff` calls and the `ls-files -- <declared>` calls that take seat-controlled paths run with
`GIT_LITERAL_PATHSPECS=1` set on THOSE calls only (capture's `:(top,exclude,literal)` filters must keep working, so never
module-wide). (2) Fix the module docstring to the actual, safe behaviour (a symlink is stored as a link entry, never
followed, never materialized outside the candidate); add a test that a captured symlink pointing outside the root cannot
produce a file outside the candidate during transfer — if it can, refuse it at transfer instead. (3) Every
`os.lstat` / `os.readlink` loop reachable from an `async def` runs via `asyncio.to_thread`. (4) Decode git's C-quoted
header paths in `_patch_sections` / `_patch_section` (one helper), so a non-ASCII path transfers. (5) `_materialize`
verifies `base_ref` once (`rev-parse --verify <base>^{commit}`); a path absent at base is a new file, any other
`git show` failure refuses the transfer (`recovery_stale`, fail-closed). (6) No code change; a one-line comment at the
discard ordering documents why it is safe.

**M5 — Cancel-safe attempt settlement (E: 61dfc, b202, first half of 18cc).** In `_run_attempt`:
- New engine state `self._settlements: Set[asyncio.Task]`; constant `_SETTLE_SINK_TIMEOUT_S = 10.0` next to
  `_CANCELLED_ATTEMPT_ERROR`.
- `_settle_attempt(ctx, task, record, *, attempt, attempt_uid, job_id, pool) -> None` never raises: pool release first
  (`except Exception` logged), then `_spec_rows_for` + `sink.write_attempt` together under
  `asyncio.wait_for(..., _SETTLE_SINK_TIMEOUT_S)` (`Exception` / `TimeoutError` logged at warning). It replaces both the
  normal-path release/sink block and `_settle_cancelled_attempt`.
- `_shielded(coro)`: `ensure_future`, add to `self._settlements` with `add_done_callback(self._settlements.discard)`,
  `await asyncio.shield(t)`.
- An outer guarded region opens right after admission; the declared-files block moves inside it. The record is built
  synchronously and registered (`_latest_attempt`, and the caller's `attempts_log` when given) BEFORE any await; a
  `settling` flag prevents a second release or a duplicate telemetry row when the cancel lands inside the normal-path
  settlement. The outer `except asyncio.CancelledError` builds the cancelled record when none exists (with
  `escalated_from` stamped like the normal path), settles under `_shielded` unless already settling, and always re-raises.
- A cancel that arrives after the dispatch finished keeps the attempt's real record (owner default); only the
  `TaskResult` says the task was cancelled.

**M6 — The attempt list survives cancellation (E: f7e5, second half of 18cc).** `_run_task` owns
`attempts: List[AttemptRecord]` and passes it to `_run_task_attempts` (which drops its local list), to both
`_run_attempt` calls as `attempts_log`, and through `_repair_on_same_seat`. Records are appended by `_run_attempt`
(no more `attempts.append(rec)` in the caller); a later re-stamp of the same attempt replaces `attempts[-1]`. On
`CancelledError` `_run_task` stores `list(attempts)` in `self._cancelled_attempts[(job_id, task_id)]` and re-raises;
`runner()` builds the cancelled `TaskResult` from that list (diagnostic: the last record's `error` when its
`error_class == "CancelledError"`, otherwise "task cancelled after attempt N") and pops every `(job_id, tid)` key in a
`finally`. `run_chunk`'s public signature does not change.

**M7 — Roster cleanups (F).** `ChunkAssigner.assign` builds its batches from `partition_wave(wave)`: an exclusive batch
(`is_exclusive_batch`) stays alone, every other batch is re-chunked by seat count. Output is identical for empty,
all-exclusive, all-parallel and mixed waves. Remove `eligible_seats_for_tier`, `RosterConfig.expert_tier_seats`,
`tests/flows/dev_loop/test_tier_seat_hint.py`, `test_roster.py::test_eligible_seats_for_tier_plain_only` (and its import),
the two lines of `wiki/experts/expert-stages-and-scope-grid.md` (83-84) and the symbol entry in
`tests/experts/test_expert_stages_docs.py` (line 28). `RosterConfig` has no `extra="forbid"`, so a roster YAML that still
carries the key loads unchanged. `test_shipped_template_strong_plain_split` already passes on dev (`ae9a1240e1`) and
must stay green.

**M8 — Nova model smoke (G).** `roster.py` gains `async def default_smoke(seat: RosterSeat, model: str) -> bool`
(matches `SmokeFn`): `True` without I/O for any backend other than `nova`; for `nova` one bounded aiohttp
`POST {base}/chat/completions` (`max_tokens: 1`) with the key and base URL resolved exactly as `NovaCodeDispatcher` does
(`_resolve_bedrock_api_key()`, `_resolve_base_url(model)`; lazy import inside the function, like the agy import in
`_probe_one`). `False` on HTTP 404, on a 400 whose body names the model as unknown/unsupported, on 401/403, and when
the key or base URL cannot be resolved; `True` (with a warning log) on 429, 5xx or a transport error, so a transient
outage never removes a seat for the whole execution. The engine default probe becomes
`RosterProbe(smoke=default_smoke, smoke_timeout_s=roster.smoke_timeout_s)`; the installer keeps `smoke=None`.
No test may perform a network call.

**M9 — Routing wording and the fidelity red (H).** Fix the four docstrings/comments named in H. For a standard task whose
strong escalation set is spent, the retry diagnostic becomes `strong_seat_unavailable: no strong MCP seat left to escalate <task>`
(complex/unknown keep `complex_model_unavailable`); it is a diagnostic token only (not added to `ERROR_CODES`; nothing
parses it). For bb48e32ffe15 the default decision is **the FEAT-1039 hold wins** (AC4: review is mandatory before a
replacement): a fidelity violation that left work is held; escalation applies to the replacement attempt after the
reviewer's `redispatch`. A `discard` reruns on the planned seat (`pending_seed` skips discard receipts, so no failed seat
is remembered). Today a reviewed `redispatch` of a standard task to a strong seat is refused at dispatch
(`standard_seat_unavailable`, `_run_attempt`'s FEAT-987 check) and stays "awaiting dispatch" forever. So add
`_reviewed_escalation(ctx, task, seat, *, execution_id, pool) -> str`, called once in `_run_attempt` when neither
`escalated_from` nor `repair_from` is set: it returns the original seat label when strong models are configured, the
target seat is strong, the reviewed seed is a `redispatch` to another seat, and `_escalates` holds for the original
seat; `_run_attempt` uses it as `escalated_from`. First confirm that the hold is the cause of the red; then update
`test_fidelity_violation_escalates_standard_task` to assert the hold, resolve with `redispatch`, run again, and assert
the replacement runs on a strong seat with `escalated_from` set; with no strong seat the result is held (not
`fidelity_violation`). If the cause is something else, fix the code so the existing assertions hold and explain it in
the Completion Note.

**M10 — Worker guidance (all of the above).** The four guidance copies (`.claude/agents/sdd-worker.md`,
`packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md`, `.codex/agents/sdd-worker.toml`,
`packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml`) say: review every attempt a
`recovery_review_required` / `recovery_held` names; at most one non-discard decision per task, discard the others; a
`recovery_conflict` naming a sibling means discard this attempt; `redispatch` needs `repair_unsuitable`; `salvage`
needs `remaining_work`; every non-discard decision needs a free attempt number; the meaning of `recovery_route_unavailable`,
`recovery_budget_exhausted`, `feedback_ineligible` and `strong_seat_unavailable`; `coder_delivery_report` carries
`recovery_metrics`. **Host-applied**: worker seats cannot write `.claude/agents/` (native sandbox deny list), and the
parity test requires host and packaged copies to be identical, so the host session applies all four copies.

### Integration Points
| Point | Change |
|---|---|
| `coder_resolve_recovery` (toolkit `toolkit.py:487`) | New refusals: `recovery_conflict` (sibling handoff), `recovery_review_required` (AC5 evidence), `recovery_route_unavailable`, `recovery_budget_exhausted`. Two new optional payload fields. |
| `coder_run_chunk` | `recovery_review_required` details carry `attempt_uids`. |
| `coder_delivery_report` | Adds `recovery_metrics`. |
| `coder_record_feedback` | New refusal `feedback_ineligible`. |
| `coder_plan` (roster probe) | A nova seat with an unserved model is unavailable with a reason. |
| `coder_wait` / `TaskResult.diagnostics` | `recovery_held` lists every pending attempt; `strong_seat_unavailable` token; cancelled tasks keep every attempt. |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: handoff uniqueness | R6 | `RecoveryStore._inventory_sync`, `owned_by`, `_read_json` — verified: `recovery.py:1257-1268` | Goal 1, AC1-3 | sibling check, lock dict, message changes | ~60 |
| M2: AC5 rules | R6 | `_eligible_retry_labels` (`engine.py:2457`), `_free_attempt`'s `taken` (`engine.py:2530`), `_reviewed_seat` (`engine.py:4192`) | Goal 2, AC4-7 | 2 model fields, checks, 1 route helper, 2 codes | ~90 |
| M3: metrics + feedback gate | R2 | `RecoveryStore.metrics` (`recovery.py:1521`), `_recovery_cause` (`engine.py:3523`) | Goal 3, AC8-9 | 1 store method, 2 call sites, 1 code | ~35 |
| M4: recovery.py hardening | R6 | `_unsafe_reason`, `_git_bytes` env, `asyncio.to_thread` | Goal 4, AC10-13 | 1 unquote helper, guards | ~70 |
| M5: cancel-safe settlement | R6 | FEAT-974 `_settle_cancelled_attempt` (`engine.py:4981`), `ExecutionPool.release` (`pool.py:387`) | Goal 5, AC14-17 | 2 helpers, restructured guard | ~100 |
| M6: attempt list ownership | R6 | `_run_task` (`engine.py:5476`), `runner()` (`engine.py:5947`) | Goal 5, AC18-19 | list threading, 1 dict | ~50 |
| M7: roster cleanups | R2 | `partition_wave` (`task_scheduler.py:113`), `is_exclusive_batch` (`task_scheduler.py:165`) | Goal 6, AC20-22 | deletions + 8-line loop | ~10 |
| M8: nova smoke | R7 | `SmokeFn` path in `RosterProbe` (`roster.py:20`, `124-255`), `NovaCodeDispatcher._resolve_bedrock_api_key` / `_resolve_base_url` (`dispatchers/nova.py:153`, `185`). Nothing calls a model-existence check today: no `SmokeFn` implementation under `packages/*/src` | Goal 7, AC23-24 | 1 function | ~45 |
| M9: wording + fidelity red | R6 | `_run_task_attempts` (`engine.py:5497`), `_reviewed_seed`, `_escalates` | Goal 8, AC25-26 | strings, 1 helper, test | ~40 |
| M10: worker guidance | R6 | the four guidance copies, `scripts/sdd/check_asset_sync.py` | Goal 9, AC27 | prose | ~30 |

Totals: 10 modules — reuse 2 · stdlib/platform 0 · dependency 0 · single change 7 · new 1 · deferred 0 · est. new LOC ~505

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | codes, message content, lock scope and check placement fixed in §2 | |
| M2 | yes | field names, rule placement, digest helper, two codes fixed in §2 | |
| M3 | yes | key name, store method, code fixed in §2 | |
| M4 | yes | each of the six items fixed in §2 | |
| M5 | yes | helpers, constant, ordering and flag fixed in §2 (research design) | |
| M6 | yes | list ownership and runner contract fixed in §2 | |
| M7 | yes | loop shape and the deletion list fixed in §2 | |
| M8 | yes | status mapping and wiring fixed in §2 | |
| M9 | yes | token text and default decision fixed in §2 | |
| M10 | no | | host-applied: `.claude/agents/` is OS-denied to worker seats |

### Module 1: handoff uniqueness
- **Paths**: `recovery.py` (`_resolve_sync`, `pending_seed`), `engine.py` (`_require_no_pending_recovery`, `_resolve_owned`, the `recovery_held` diagnostic, `__init__`)
- **Tests**: `test_delivery_recovery.py`

### Module 2: AC5 rules
- **Paths**: `models.py` (`RecoveryResolution`, `ERROR_CODES`), `recovery.py` (`_resolve_sync`, `completed_resolution`, digest helper), `engine.py` (`_resolve_owned`, `_reviewed_seat` + the shared route helper, budget helper)
- **Tests**: `test_delivery_recovery.py`, `test_models.py`

### Module 3: metrics + feedback gate
- **Paths**: `engine.py` (`delivery_report`, `record_feedback`), `recovery.py` (`hold_cause`), `models.py` (`ERROR_CODES`), `toolkit.py` (docstrings of `coder_delivery_report` / `coder_record_feedback` only)
- **Tests**: `test_delivery_recovery.py`, `test_models.py`

### Module 4: recovery.py hardening
- **Paths**: `recovery.py`
- **Tests**: `test_delivery_recovery.py`

### Module 5: cancel-safe settlement
- **Paths**: `engine.py` (`_run_attempt`, `_settle_cancelled_attempt` → `_settle_attempt`, `_shielded`, `__init__`)
- **Tests**: `test_engine_dispatch.py`

### Module 6: attempt list ownership
- **Paths**: `engine.py` (`_run_task`, `_run_task_attempts`, `_repair_on_same_seat`, `run_chunk.runner`)
- **Tests**: `test_engine_dispatch.py`, `test_engine_validation_gate.py`

### Module 7: roster cleanups
- **Paths**: `roster.py` (`ChunkAssigner.assign`, delete `eligible_seats_for_tier`), `models.py` (delete `RosterConfig.expert_tier_seats`), `wiki/experts/expert-stages-and-scope-grid.md`
- **Tests**: `test_roster.py`, `tests/experts/test_expert_stages_docs.py`, DELETE `tests/flows/dev_loop/test_tier_seat_hint.py`

### Module 8: nova smoke
- **Paths**: `roster.py` (`default_smoke`), `engine.py` (default probe at `__init__`)
- **Tests**: `test_roster.py`

### Module 9: wording + fidelity red
- **Paths**: `engine.py` (docstrings, comment, `no_retry_code`), `roster.py` (`eligible_seats` docstring)
- **Tests**: `test_engine_dispatch.py`

### Module 10: worker guidance (host-applied)
- **Paths**: the four guidance copies named in §2 M10
- **Tests**: `test_delivery_recovery.py::test_worker_recovery_guidance_parity`, `scripts/sdd/check_asset_sync.py`

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_second_non_discard_handoff_for_task_is_refused` | 1 | Two captured holds for task T, same owner and worktree. Resolve A `repair` (transfer verified), then B `repair` → `recovery_conflict` whose message names A; B `discard` → accepted; `pending_seed` returns A. Fails on dev (B accepted, then `pending_seed` raises `recovery_stale`). |
| `test_pending_recovery_error_lists_every_attempt` | 1 | Two pending holds for T → one `CoderFailure` `recovery_review_required`, `details["attempt_uids"]` == both, sorted. Fails on dev (one uid). |
| `test_recovery_held_diagnostic_names_sibling_attempts` | 1 | Same-seat repair red twice → the `recovery_held` line names both attempt uids. Fails on dev. |
| `test_redispatch_requires_repair_unsuitable` | 2 | `redispatch` without `repair_unsuitable` → `recovery_review_required`; with it → accepted. |
| `test_salvage_requires_remaining_work` | 2 | `salvage` / `reuse` without `remaining_work` → `recovery_review_required`; existing `reuse`/`salvage` tests gain a `remaining_work`. |
| `test_pre_change_payload_replays_unchanged` | 2 | A resolution payload without the new fields hashes to the same digest as before (literal digest computed on dev) and replays its stored receipt. |
| `test_reviewed_route_unavailable_is_refused_at_decision` | 2 | `repair` when the original seat is not eligible, `redispatch` with no other eligible seat → `recovery_route_unavailable` and no `decision.json` written. |
| `test_reviewed_decision_refused_when_budget_spent` | 2 | All attempt numbers taken → `recovery_budget_exhausted` for any non-discard decision; `discard` still accepted. |
| `test_delivery_report_exposes_recovery_metrics` | 3 | `"recovery_metrics" in report` with `feedback_eligible`. |
| `test_feedback_refused_for_non_defect_recovery_cause` | 3 | Held attempt with cause `infrastructure` → `feedback_ineligible`; cause `implementation_defect` → recorded; no hold → recorded. |
| `test_unsafe_reason_rejects_pathspec_magic` | 4 | `":!x"`, `":(exclude)x"` refused. Fails on dev. |
| `test_quoted_non_ascii_path_transfers` | 4 | A captured non-ASCII file is transferred. Fails on dev. |
| `test_materialize_bad_base_ref_is_refused` | 4 | An invalid `base_ref` refuses the transfer instead of writing a "new file". Fails on dev. |
| `test_outside_symlink_never_materialized_outside_candidate` | 4 | Transfer of a captured outside-root symlink writes nothing outside the candidate. |
| `test_cancel_in_declared_files_window_releases_seat` | 5 | Cancel during the declared-files read → reservation released, record stored. Fails on dev. |
| `test_hung_sink_does_not_block_cancellation` | 5 | `write_attempt` never returns, timeout patched to 0.1 → the job task raises `CancelledError` within 2 s. Fails on dev. |
| `test_raising_sink_still_settles_cancelled_attempt` | 5 | `write_attempt` raises `RuntimeError` → record stored, seat released. |
| `test_double_cancel_stores_record_before_release` | 5 | Hold `pool._condition`, cancel twice → `_latest_attempt` already holds the cancelled record; after release the reservation is freed. Fails on dev. |
| `test_cancel_after_dispatch_keeps_attempt_record` | 5+6 (in TASK-6599: needs the attempt list) | A sink whose `write_attempt` raises `CancelledError` → `attempts[0].seat_label == "a"`. Fails on dev (`attempts == []`). |
| `test_cancelled_retry_keeps_earlier_attempt` | 6 | `{"nova": "fail", "codex": "cancelled"}` → seat labels `["a", "b"]`. Fails on dev (`["b"]`). |
| `test_assign_uses_partition_wave` | 7 | Spy on `roster.partition_wave`; existing `test_assign_*` tests pass unchanged. |
| `test_shipped_template_strong_plain_split` | 7 | Already green on dev (`ae9a1240e1`); stays green. |
| `test_default_smoke_*` | 8 | In-process stub (no network): 200 → True; 404 → False; 400 naming the model → False; 401 → False; 503 / connection error → True; non-nova backend → True with no request; missing key → False. |
| `test_engine_default_probe_has_smoke` | 8 | `SddCoderEngine(roster)._probe._smoke is default_smoke` (or equivalent). |
| `test_standard_failure_has_no_native_handoff` | 9 | Assertion changes to `"strong_seat_unavailable" in d and "standard_seat_unavailable" not in d`. |
| `test_fidelity_violation_escalates_standard_task` | 9 | Per §2 M9: hold, `redispatch`, replacement on a strong seat with `escalated_from`; no strong seat → held. Green. |
| `test_worker_recovery_guidance_parity` | 10 | existing; host == packaged copies. |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
- packages/ai-parrot/tests/flows/dev_loop/test_task_scheduler.py
- packages/ai-parrot/tests/experts/test_expert_stages_docs.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py
- packages/ai-parrot/tests/memory/dynamics/test_coder_evidence.py
- packages/ai-parrot/tests/flows/dev_loop/test_subagent_parity.py
markers: none

### Test Data / Fixtures
Reuse the fixtures already in `test_delivery_recovery.py` (`_init_repo`, `_git`, the capture/hold helpers) and
`test_engine_dispatch.py` (`FakeDispatcher` behaviours `cancelled`, `cancelled_late`, `block`, `fail`; `_RecordingSink`).
Add new `FakeDispatcher` behaviours without changing existing ones.

### Validation Notes
> Run from the feature worktree with `PYTHONPATH=packages/ai-parrot/src` (the shared venv is editable-installed
> against the main checkout). Before M9, `test_fidelity_violation_escalates_standard_task` (M9) is a known red on
> `origin/dev` @ `fa8b022ce9` (`test_shipped_template_strong_plain_split` passes there since `ae9a1240e1`).

## 5. Acceptance Criteria
- [ ] AC1 `_resolve_sync` refuses a second non-discard decision for a task while a sibling's non-discard handoff is
      pending transfer or released-unseeded (`recovery_conflict` naming the sibling); a `discard` is always accepted.
- [ ] AC2 `recovery_review_required` from `_require_no_pending_recovery` names every pending attempt and carries
      `attempt_uids`; the `recovery_held` diagnostic names every pending attempt of the task.
- [ ] AC3 Sibling resolutions of one task are serialized per `(execution_id, task_id)` (the re-keyed `_resolution_locks`); `pending_seed` names both uids when it
      still finds an ambiguous inventory.
- [ ] AC4 `redispatch` without `repair_unsuitable` is refused.
- [ ] AC5 `salvage` / `reuse` without `remaining_work` is refused.
- [ ] AC6 A payload recorded before this change replays with an unchanged digest; the digest and the stored evidence use
      one helper.
- [ ] AC7 `repair` / `redispatch` with no eligible route are refused with `recovery_route_unavailable`, and any non-discard
      decision with no attempt number left with `recovery_budget_exhausted`, before any receipt is written; both codes
      are in `ERROR_CODES`.
- [ ] AC8 `delivery_report` returns `recovery_metrics`.
- [ ] AC9 `record_feedback` refuses `feedback_ineligible` for a held attempt whose cause is not `implementation_defect`;
      `feedback_ineligible` is in `ERROR_CODES`.
- [ ] AC10 `_unsafe_reason` refuses a leading `:`; seat-controlled pathspecs run with `GIT_LITERAL_PATHSPECS=1` on those
      calls only; capture's magic pathspecs still work (existing capture tests green).
- [ ] AC11 The module docstring matches symlink behaviour; an outside-root symlink is never materialized outside the
      candidate.
- [ ] AC12 No `os.lstat` / `os.readlink` call runs on the event loop in `recovery.py`'s async paths.
- [ ] AC13 C-quoted header paths are decoded; an invalid `base_ref` refuses the transfer.
- [ ] AC14 A cancel anywhere between `pool.admit` and the end of `_run_attempt` releases the reservation exactly once and
      writes at most one telemetry row.
- [ ] AC15 The attempt record is registered before any await that follows its construction; a double cancel cannot
      observe a missing record.
- [ ] AC16 The settlement sink write is bounded by `_SETTLE_SINK_TIMEOUT_S`; a raising or hung sink never replaces or delays
      the `CancelledError` beyond that bound; shielded settlement tasks are strongly referenced.
- [ ] AC17 The cancelled record carries `escalated_from` like the normal path.
- [ ] AC18 A cancelled task's `TaskResult.attempts` holds every attempt made for it, in order.
- [ ] AC19 `_cancelled_attempts` never leaks entries after a job (task or whole-job cancel).
- [ ] AC20 `ChunkAssigner.assign` uses `partition_wave` / `is_exclusive_batch`; the FEAT-560 AC-3 grep
      (`grep -rnE "not [a-z_]+(\[0\])?\.parallel" packages/ai-parrot/src`) finds nothing in `roster.py`.
- [ ] AC21 `eligible_seats_for_tier` and `expert_tier_seats` no longer exist anywhere under `packages/` or `wiki/`; a roster
      YAML that still carries `expert_tier_seats` loads.
- [ ] AC22 `test_shipped_template_strong_plain_split` stays green (fixed on dev by `ae9a1240e1`).
- [ ] AC23 A nova seat whose model the endpoint rejects (404, or 400 naming the model) is unavailable with a reason at
      plan time; transient errors keep the seat available; no test performs a network call.
- [ ] AC24 The engine's default probe uses `default_smoke`; the installer's probe is unchanged.
- [ ] AC25 The four docstrings/comments describe the FEAT-987/1040 rule; a standard task with no strong seat left gets
      `strong_seat_unavailable`.
- [ ] AC26 `test_fidelity_violation_escalates_standard_task` is green and asserts the decided behaviour: hold, reviewed
      `redispatch`, replacement on a strong seat via `_reviewed_escalation`.
- [ ] AC27 The four guidance copies describe M1-M3 and M9; the parity test and `check_asset_sync.py` pass.
- [ ] AC28 Every test in §4 exists; the ones marked "fails on dev" fail without the fix. All Validation Contract files
      pass; `ruff check` is clean on the changed files.

## 6. Codebase Contract

Verified against `origin/dev` @ `fa8b022ce9`.

### Verified Imports
```python
import asyncio  # engine.py, recovery.py (already imported)
from parrot.flows.dev_loop.task_scheduler import TaskRef  # roster.py:15 (extend with partition_wave, is_exclusive_batch)
from parrot.flows.dev_loop.task_scheduler import partition_wave, is_exclusive_batch  # task_scheduler.py:113, :165
from parrot.flows.dev_loop.dispatchers.nova import NovaCodeDispatcher  # dispatchers/nova.py:71 (lazy, inside default_smoke)
```

### Existing Signatures
```python
# sdd_coder/recovery.py
class RecoveryStore:  # :229
    async def pending_attempts(self) -> Dict[str, str]  # :677  attempt_uid -> task_id, held with snapshot
    def completed_resolution(self, attempt_uid, execution_id, worktree, task_id, resolution)  # :841
    def _resolve_sync(self, attempt_uid: str, execution_id: str, res: RecoveryResolution,
                      classify: Callable[[str], str]) -> Tuple[RecoveryReceipt, bool]  # :904
    @staticmethod
    def _unsafe_reason(rel: str) -> str  # :1151
    def pending_seed(self, execution_id: str, task_id: str, worktree: str) -> Optional[Dict[str, Any]]  # :1253
    async def metrics(self) -> Dict[str, Any]  # :1521
# sdd_coder/engine.py
class CoderFailure(Exception):  # :185
    def __init__(self, code: str, message: str, **details: Any) -> None
_CANCELLED_ATTEMPT_ERROR = "CancelledError: attempt cancelled during dispatch"  # :198
_MAX_ATTEMPT_NUMBER = 20  # :201
class SddCoderEngine:
    # __init__: self._probe = probe or RosterProbe(smoke_timeout_s=roster.smoke_timeout_s)  # :609
    async def delivery_report(self, feature: str, worktree: str, task_id: str, execution_id: str) -> Dict[str, Any]  # :1980
    async def _free_attempt(self, ctx: _FeatureCtx, task_id: str, requested: int, execution_id: Optional[str]) -> int  # :2530
    async def record_feedback(self, feature: str, worktree: str, feedback: CoderFeedback,
                              execution_id: Optional[str] = None) -> CoderFeedbackReceipt  # :3029
    @staticmethod
    def _recovery_cause(result: TaskResult) -> str  # :3523
    async def _require_no_pending_recovery(self, task_id: str) -> None  # :4055
    async def _resolve_owned(self, ctx: _FeatureCtx, task_id: str, execution_id: str, attempt_uid: str,
                             resolution: RecoveryResolution) -> Dict[str, Any]  # :4149
    async def _reviewed_seat(self, ctx, task, seat, pool, execution_id) -> RosterSeat  # :4192
    async def _run_attempt(self, ctx, task, seat, *, attempt: int, job_id: str, execution_id=None, pool=None,
                           repair_from=None, verdict=None, escalated_from: str = "")  # :4592
    async def _settle_cancelled_attempt(self, ctx, task, collector, *, assessment, attempt, attempt_uid, job_id, pool)
        -> AttemptRecord  # :4981
    async def _select_native_retry_seat(self, pool, tried_seats, *, eligible_labels=None)  # :5353
    async def _select_retry_seat(self, pool, failed_label, tried_seats, *, eligible_labels=None)  # :5383
    async def _repair_on_same_seat(self, ctx, task, seat, *, red, attempt, job_id, execution_id, pool)  # :5433
    async def _run_task(self, ctx, task, seat, *, job_id, execution_id=None, pool=None) -> TaskResult  # :5476
    async def _run_task_attempts(self, ctx, task, seat, *, job_id, execution_id=None, pool=None) -> TaskResult  # :5497
    async def run_chunk(self, feature: str, worktree: str, task_ids: List[str], execution_id=None) -> CoderJob  # :5839
# sdd_coder/models.py
ERROR_CODES: frozenset[str]  # :51
class RosterConfig:  # expert_tier_seats at :363-366
class RecoveryPathDisposition(BaseModel):  # path, layer, action: Literal["reuse", "exclude"], reason
RecoveryDecision = Literal["adopt", "salvage", "repair", "redispatch", "discard", "reuse"]  # :567
class RecoveryResolution(BaseModel):  # :570, extra="forbid", str_strip_whitespace=True, no defaulted field
# sdd_coder/roster.py
SmokeFn = Callable[[RosterSeat, str], Awaitable[bool]]  # :20
_KEY_RULES: Dict[str, tuple[str, ...]]  # :22
class RosterProbe:  # __init__(self, *, config_getter=conf.config.get, which=shutil.which, smoke: Optional[SmokeFn] = None, smoke_timeout_s: int = 60)
    async def _probe_one(self, seat: RosterSeat, excluded: Set[ModelKey]) -> SeatProbeResult  # :77
def eligible_seats(assessment, seats, policy) -> List[RosterSeat]  # :276
def eligible_seats_for_tier(tier, seats, policy, config) -> List[RosterSeat]  # :318
class ChunkAssigner:
    def assign(self, wave: List[TaskRef], task_files: Dict[str, str], *,
               eligible_labels: Optional[Dict[str, Set[str]]] = None) -> List[PlanChunk]  # :360
# dev_loop/task_scheduler.py
def partition_wave(wave: Sequence[TaskRef]) -> List[List[TaskRef]]  # :113
def is_exclusive_batch(batch: Sequence[TaskRef]) -> bool  # :165
# dev_loop/dispatchers/nova.py
class NovaCodeDispatcher(LLMCodeDispatcher):  # :71
    @staticmethod
    def _resolve_bedrock_api_key() -> str  # :153
    @staticmethod
    def _resolve_base_url(model: Optional[str]) -> str  # :185, raises DispatchExecutionError when unresolvable
```

### Does NOT Exist
- No sibling-handoff check anywhere in `recovery.py` / `engine.py`; no per-task resolution lock.
- No `repair_unsuitable` / `remaining_work` field; no `recovery_route_unavailable`, `recovery_budget_exhausted` or
  `feedback_ineligible` code; no `RecoveryStore.hold_cause` / `hold_record`; no `_taken_attempt_numbers`.
- No caller of `RecoveryStore.metrics()` outside tests.
- No `_settle_attempt`, `_shielded`, `_settlements`, `_cancelled_attempts` or `_SETTLE_SINK_TIMEOUT_S`.
- No `SmokeFn` implementation under `packages/*/src` (no `default_smoke`).
- No `strong_seat_unavailable` token.
- No `partition_wave` import in `roster.py`.

### Edit Sites (Blueprint Anchors)
| File | Anchor | Line | Action |
|---|---|---|---|
| `sdd_coder/recovery.py` | `        prior = _existing()` (in `_resolve_sync`) | ~920 | INSERT the sibling and AC5 checks after the replay return |
| `sdd_coder/recovery.py` | `                raise RecoveryReviewError("recovery_stale", "ambiguous or unverifiable recovery handoff")` | ~1283 | MODIFY message |
| `sdd_coder/recovery.py` | `        if any(ch in rel for ch in "*?[]\\") or rel.startswith(".git/")` | ~1157 | MODIFY (leading `:`) |
| `sdd_coder/engine.py` | `        for other, other_task in sorted((await self._recovery.pending_attempts()).items()):` | ~4061 | MODIFY |
| `sdd_coder/engine.py` | `                    + f"\nrecovery_held: attempt {rec.attempt_uid} left work that was retained for review "` | ~5622 | MODIFY |
| `sdd_coder/engine.py` | `        self.roster, self._probe = roster, probe or RosterProbe(smoke_timeout_s=roster.smoke_timeout_s)` | ~609 | MODIFY |
| `sdd_coder/engine.py` | `no_retry_code = "standard_seat_unavailable" if is_standard else "complex_model_unavailable"` | ~5705 | MODIFY |
| `sdd_coder/roster.py` | `exclusive = [t for t in ordered if not t.parallel]` | ~393 | REPLACE with the partition loop |
| `sdd_coder/roster.py` | `def eligible_seats_for_tier(` | ~318 | DELETE function |
| `sdd_coder/models.py` | `    expert_tier_seats: Dict[str, Literal["complex", "standard", "cheap"]] = Field(` | ~363 | DELETE field + docstring |

---

## 7. Implementation Notes & Constraints
- `asyncio.CancelledError` always propagates out of `_run_attempt`, `_run_task` and `runner()`'s task; never swallow it.
- The AC5 rules and the sibling check must run AFTER the replay check in `_resolve_sync` and never as Pydantic
  validators: a stored receipt must keep replaying (`test_resolution_replay_and_dispatch`,
  `test_review_resolution_replay_conflict_and_concurrency` stay green).
- `decision.json` stays write-once (compare-and-swap via `os.link`). No re-deciding.
- Never set `GIT_LITERAL_PATHSPECS` module-wide (capture uses `:(top,exclude,literal)` magic).
- Ledger linkage: M1 ← fef87537cbce; M2 ← e0e44a83333f; M3 ← a2ee0b8a04e4; M4 ← 6ceb9b54b06f; M5 ← 61dfc273a2c6,
  b202be190a8b, 18cc0239f9a7; M6 ← f7e5ddb6f88b, 18cc0239f9a7; M7 ← b55431ca18d5, 0af9c12f991c, 262bbf38df9f
  (9d83f951bdc6 closed: fixed by `ae9a1240e1`); M8 ← 506c047f5955; M9 ← 882cc020e330, ccabb38def33, bb48e32ffe15. Each task carries one
  `**Discovered-from**` line per issue.

### Known Risks / Gotchas
- `model_dump()` includes defaults: adding the two fields without the `exclude_defaults=True` helper would change every
  payload digest and make `pending_seed`'s evidence check (`sha256(_canonical(evidence)) != digest`) raise
  `recovery_stale` on stored handoffs. Use one helper for hashing AND storing.
- `engine.py` is edited by M1, M2, M3, M5, M6, M8 and M9: tasks run sequentially (exclusive).
- `test_engine_dispatch.py`'s `FakeDispatcher` is shared by many tests; add behaviours, never change existing ones.
- A parallel brainstorm, `sdd/proposals/sdd-coder-cheap-tier-utility-seat.brainstorm.md` (FEAT-1048/1049 reservations),
  plans a "preferred pass" in `ChunkAssigner` and quotes `eligible_seats_for_tier` / `expert_tier_seats` in its contract
  as evidence only (its design adds `complexity.cheap_models`). Whichever lands second rebases; its spec must drop those
  two contract lines.
- The live BRIEF-experience-generations worker uses the sdd-coder MCP server from the main checkout; nothing here
  changes its running server until the merge.
- M10 cannot be done by a worker seat (`.claude/agents/` is OS-denied). The host session applies it.

## Worktree Strategy
One feature worktree (`feat-FEAT-1050-sdd-coder-engine-tech-debt-2`). Tasks run sequentially (shared `engine.py` /
`recovery.py` / `models.py` / `roster.py`). Suggested order: M10 (host) → M1 → M2 → M3 → M4 → M5 → M6 → M7 → M8 → M9.
No exclusive resources; no dependency on another feature.

## Decisions

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:52afaec2294080168ecda6f3dd1d4fb8c73111adfe93fb69680216032d4a3b3c evaluation_digest=sha256:cbf18566d806c8e9d716a65865c1610dc177c74e630c9f1054a805d1f0aa0559 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/699263459083/scratchpad/dev-clone/sdd/specs/sdd-coder-engine-tech-debt-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: cancellation, ledger-fix, recovery, roster, sdd-coder
- Targets resolved: 0/0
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
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "cancellation",
      "ledger-fix",
      "recovery",
      "roster",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/699263459083/scratchpad/dev-clone/sdd/specs/sdd-coder-engine-tech-debt-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:cbf18566d806c8e9d716a65865c1610dc177c74e630c9f1054a805d1f0aa0559",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:52afaec2294080168ecda6f3dd1d4fb8c73111adfe93fb69680216032d4a3b3c",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions
- None blocking. Owner decisions taken on 2026-12-19: include all four design-level issues; no withdraw marker; file
  and include the two red tests. Defaults chosen by this spec (changeable in review): `_SETTLE_SINK_TIMEOUT_S = 10.0`;
  a cancel after a finished dispatch keeps the real record; transient smoke errors keep a seat available; the FEAT-1039
  hold wins over the FEAT-1040 automatic escalation; the legacy `reuse` follows the salvage rules for new resolutions.

## 9. Design Research Cross-Check
Not applicable (ledger fix). Research: three read-only lanes (recovery, cancellation, roster) on 2026-12-19 against
`origin/dev` @ `90141ca240` (code identical at `fa8b022ce9`).

## 10. Documentation
`docs.policy: none`. Internal behaviour; MCP tool schemas gain optional fields and error codes documented in the worker
guidance (M10) and tool docstrings. `wiki/experts/expert-stages-and-scope-grid.md` loses the two lines naming removed API.

## Revision History
| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | /sdd-fix (agent:sdd-fix:0ec84918) | Initial spec from `fixgroup:6d3b2c565ec3` |
| 0.2 | 2026-12-19 | /sdd-fix (agent:sdd-fix:0ec84918) | /sdd-task review: re-key the existing `_resolution_locks`; `hold_record`; budget for every non-discard decision; salvage needs `remaining_work` only (a one-path snapshot must stay resolvable) |
| 0.3 | 2026-12-19 | /sdd-fix (agent:sdd-fix:0ec84918) | /sdd-task contracts: 9d83f951bdc6 already fixed by `ae9a1240e1` (closed, dropped from M7); M9 resolves with `redispatch` plus `_reviewed_escalation` (a reviewed redispatch to a strong seat was undispatchable); the after-dispatch cancel test moves to M6; M8 line refs |
