# TASK-6595: Enforce FEAT-1039 AC5 at decision time: repair_unsuitable, remaining_work, route and attempt budget

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6594
**Assigned-to**: unassigned
**Discovered-from**: `issue:e0e44a83333f`

---

## Context

Spec §1 B, §2 M2. `f201d0f812` added the five decisions and routing, but nothing records why repair was unsuitable
before a `redispatch`, `salvage` documents no remaining work, and a decision whose route cannot run (or whose task has
no attempt number left) is only discovered at the next dispatch.

---

## Scope

**Ladder**: R6 · reuses `_eligible_retry_labels` (engine.py:2457), `_free_attempt` taken rule (engine.py:2557), `_reviewed_seat` (engine.py:4192) · est. 90 LOC

- `RecoveryResolution`: add `repair_unsuitable: str = Field("", max_length=2000)` and
  `remaining_work: str = Field("", max_length=4000)`.
- `recovery.py`: add module helper `_resolution_payload(res) -> Dict[str, Any]`
  (`res.model_dump(mode="json", exclude_defaults=True)`) and use it at EVERY resolution dump (lines 862, 909, 977, 1073,
  1093 — verify each is a `RecoveryResolution`; never the snapshot at :91 or the receipt at :979).
- `_resolve_sync` (after the replay return and the TASK-6594 sibling check, next to the existing `actions` checks):
  `redispatch` requires `repair_unsuitable` (≥3 chars); `salvage` / `reuse` require `remaining_work` (≥3 chars);
  else `recovery_review_required`.
- `RecoveryStore.hold_record(attempt_uid) -> Optional[Dict[str, Any]]` (sync: `self._held` first, else durable `hold.json`).
- Engine: extract `_taken_attempt_numbers(ctx, task_id, execution_id) -> Set[int]` from `_free_attempt`'s local `taken()`
  (behaviour of `_free_attempt` unchanged); add `_eligible_retry_labels_for_id(ctx, task_id, *, execution_id)` that
  `_eligible_retry_labels` delegates to; add `_reviewed_route_labels(ctx, task_id, decision, original_seat, pool, execution_id)`
  used by both `_reviewed_seat` and `_resolve_owned`.
- `_resolve_owned`: after the replay check, before `self._recovery.resolve`: any non-discard decision with no free attempt
  number → `recovery_budget_exhausted`; `repair`/`redispatch` with an empty route (or no pool) → `recovery_route_unavailable`.
- `ERROR_CODES` gains `recovery_route_unavailable` and `recovery_budget_exhausted`.
- Update existing `reuse`/`salvage` test payloads (test_delivery_recovery.py:464, :617 and the parametrized test at :976)
  with a `remaining_work` (and `repair_unsuitable` for `redispatch`); add the new tests.

**NOT in scope**: requiring an excluded path for salvage (dropped in spec rev 0.2); metrics / feedback (TASK-6596); recovery.py hardening (TASK-6597).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | two RecoveryResolution fields; two ERROR_CODES |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | _resolution_payload, AC5 checks, hold_record |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | route/budget checks, extracted helpers |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | new tests; existing payloads gain the new fields |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` | MODIFY | ERROR_CODES / field defaults |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (code identical to `fa8b022ce9`). Use these exact names.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
from pydantic import Field  # models.py (already imported)
# engine.py: ExecutionPool is referenced as "ExecutionPool" (string annotation) — no new import
```

### Existing Signatures to Use
```python
# models.py
ERROR_CODES: frozenset[str]  # :51 ; "recovery_pending", at :117
class RecoveryPathDisposition(BaseModel):  # path, layer, action: Literal["reuse", "exclude"], reason: str (min 3)
RecoveryDecision = Literal["adopt", "salvage", "repair", "redispatch", "discard", "reuse"]  # :567
class RecoveryResolution(BaseModel):  # :570  model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    paths: List[RecoveryPathDisposition] = Field(..., min_length=1, max_length=2000)  # :582 (last field)
# recovery.py
digest = hashlib.sha256(_canonical(res.model_dump(mode="json"))).hexdigest()  # :862 (completed_resolution)
payload_digest = hashlib.sha256(_canonical(res.model_dump(mode="json"))).hexdigest()  # :909 (_resolve_sync)
_atomic_write(attempt_dir / f"review-{payload_digest}.json", _canonical(res.model_dump(mode="json")))  # :977
payload_digest = hashlib.sha256(_canonical(res.model_dump(mode="json"))).hexdigest()  # :1073, :1093
raise RecoveryReviewError("recovery_review_required", "a reuse decision needs at least one reused path")  # 1 occurrence
self._held  # in-memory hold records (e.g. :244, :681)
# engine.py
async def _eligible_retry_labels(self, ctx: _FeatureCtx, task: PlannedTask, *, execution_id: Optional[str] = None) -> Optional[Set[str]]  # :2457 (reads only task.task_id)
async def _free_attempt(self, ctx: _FeatureCtx, task_id: str, requested: int, execution_id: Optional[str]) -> int  # :2530
    async def taken(n: int) -> bool  # :2557 (local; uses self._branch_for / self._path_for / git branch --list)
async def _resolve_owned(self, ctx, task_id, execution_id, attempt_uid, resolution) -> Dict[str, Any]  # :4149 (replay :4155)
async def _reviewed_seat(self, ctx, task, seat, pool, execution_id) -> RosterSeat  # :4192 (label rule :4208-4211)
self._executions[execution_id]  # the execution's ExecutionPool (pool.seats)
self._recovery_meta[attempt_uid]  # includes "seat_label" for live holds (engine.py:3592-3610)
```

### Does NOT Exist
- ~~`RecoveryResolution.repair_unsuitable` / `.remaining_work`~~ — added by this task
- ~~Pydantic validators for the AC5 rules~~ — forbidden: they would break replay of stored payloads
- ~~`recovery_route_unavailable`, `recovery_budget_exhausted`~~ — added by this task
- ~~`RecoveryStore.hold_record`, `SddCoderEngine._taken_attempt_numbers`, `_eligible_retry_labels_for_id`, `_reviewed_route_labels`~~ — added here
- ~~a `PlannedTask` lookup by id~~ — none exists; use the id-based helpers above

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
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
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RecoveryResolution",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#ERROR_CODES",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._resolve_sync",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.completed_resolution",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_owned",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._free_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels"
  ]
}
```

---

## Implementation Notes

- **Digest gotcha (spec Known Risks)**: `model_dump()` includes defaults. Without `exclude_defaults=True` every stored
  digest changes and `pending_seed`'s evidence check (`sha256(_canonical(evidence)) != digest`) raises `recovery_stale`.
  Use ONE helper for hashing and storing. Today no field of `RecoveryResolution` / `RecoveryPathDisposition` has a
  default, so pre-change payloads hash identically.
- Busy seats are not a refusal: only eligibility counts (`_reviewed_seat` still raises `seat_busy` at dispatch).
- Original seat: `self._recovery_meta.get(attempt_uid, {}).get("seat_label")`, else `(hold_record(uid) or {}).get("meta", {}).get("seat_label")`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the two model fields and two error codes — *why*: payload + closed error set.
2. Add `_resolution_payload` and replace the five resolution dumps — *why*: keep digests stable.
3. Add the AC5 checks and `hold_record` — *why*: rules enforced where the decision is recorded.
4. Extract the engine helpers, then add the route/budget checks to `_resolve_owned` — *why*: refuse before a receipt exists.
5. Update existing test payloads, add tests, run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'paths: List[RecoveryPathDisposition] = Field(..., min_length=1, max_length=2000)' models.py) — :582
# AFTER it:
    repair_unsuitable: str = Field("", max_length=2000)
    """FEAT-1050: why a repair on the original seat cannot fix this; required for `redispatch`."""
    remaining_work: str = Field("", max_length=4000)
    """FEAT-1050: what the salvaged subset leaves undone; required for `salvage` and the legacy `reuse`."""

# occurrences: 1 (verified: grep -c '"recovery_pending",' models.py) — :117 ; AFTER it:
        "recovery_route_unavailable",
        "recovery_budget_exhausted",
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)
```python
# module level, near _canonical:
def _resolution_payload(res: RecoveryResolution) -> Dict[str, Any]:
    """Canonical resolution payload (FEAT-1050): defaulted fields are omitted so pre-change payloads keep their digest."""
    return res.model_dump(mode="json", exclude_defaults=True)

# occurrences: 1 (verified: grep -c 'a reuse decision needs at least one reused path' recovery.py) ; AFTER that raise:
        if res.decision == "redispatch" and len(res.repair_unsuitable) < 3:
            raise RecoveryReviewError(
                "recovery_review_required", "redispatch requires repair_unsuitable: why a repair on the same seat cannot fix it"
            )
        if res.decision in ("salvage", "reuse") and len(res.remaining_work) < 3:
            raise RecoveryReviewError(
                "recovery_review_required", "salvage requires remaining_work: what the selected subset leaves undone"
            )

    def hold_record(self, attempt_uid: str) -> Optional[Dict[str, Any]]:
        """The in-memory hold record of *attempt_uid*, else its durable hold.json; None when unknown (sync, disk I/O)."""
        # FILL IN: self._held.get(attempt_uid) or (self.root and _ATTEMPT_UID_RE.fullmatch(...) and self._read_json(self._attempt_dir(uid) / "hold.json"))
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
    async def _taken_attempt_numbers(self, ctx: _FeatureCtx, task_id: str, execution_id: Optional[str]) -> Set[int]:
        """Attempt numbers 1.._MAX_ATTEMPT_NUMBER held by a live branch or sub-worktree (the _free_attempt rule)."""
        # FILL IN: move the git branch --list + taken(n) logic out of _free_attempt (engine.py:2551-2560); _free_attempt then uses it

    async def _reviewed_route_labels(
        self, ctx: _FeatureCtx, task_id: str, decision: str, original_seat: str, pool: "ExecutionPool",
        execution_id: Optional[str],
    ) -> Set[str]:
        """Eligible seat labels for a reviewed repair (original seat) or redispatch (any other seat)."""
        allowed = await self._eligible_retry_labels_for_id(ctx, task_id, execution_id=execution_id)
        return {
            s.label
            for s in pool.seats
            if (s.label == original_seat) == (decision == "repair") and (allowed is None or s.label in allowed)
        }

# in _resolve_owned, after "if replay is not None: return replay" (verified: engine.py:4157-4158):
            if resolution.decision != "discard":
                # FILL IN: len(await self._taken_attempt_numbers(ctx, task_id, execution_id)) >= _MAX_ATTEMPT_NUMBER
                #          -> raise CoderFailure("recovery_budget_exhausted", ..., attempt_uid=attempt_uid)
                # FILL IN: for repair/redispatch: pool = self._executions.get(execution_id); original seat per Implementation Notes;
                #          empty _reviewed_route_labels(...) or no pool -> raise CoderFailure("recovery_route_unavailable", ...)
                ...
# _reviewed_seat (verified: engine.py:4208-4211) uses _reviewed_route_labels(ctx, task.task_id, seed["decision"], seed["seat"], pool, execution_id)
```
**Why**: one route rule for decision time and dispatch time; the budget rule is the same one `_free_attempt` applies.

### FILL IN checklist
- [ ] `hold_record` body — bounded by Implementation Notes
- [ ] `_taken_attempt_numbers` extraction — `_free_attempt` behaviour unchanged
- [ ] `_eligible_retry_labels_for_id` — move the body of `_eligible_retry_labels` (it reads only `task.task_id`)
- [ ] `_resolve_owned` budget + route checks — bounded by AC-3, AC-4
- [ ] replace the five resolution dumps with `_resolution_payload` — bounded by AC-2

---

## Acceptance Criteria

- [ ] AC-1 `redispatch` without `repair_unsuitable` and `salvage`/`reuse` without `remaining_work` are refused with `recovery_review_required`.
- [ ] AC-2 Every resolution hash/store uses `_resolution_payload`; a payload without the new fields has the same digest as on dev.
- [ ] AC-3 Any non-discard decision with no free attempt number → `recovery_budget_exhausted`; `discard` still accepted.
- [ ] AC-4 `repair`/`redispatch` with no eligible route (or no execution pool) → `recovery_route_unavailable`, no `decision.json` written.
- [ ] AC-5 Both codes are in `ERROR_CODES`; `_reviewed_seat` uses the shared route helper; Validation Commands pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
async def test_redispatch_requires_repair_unsuitable(tmp_path): ...
async def test_salvage_requires_remaining_work(tmp_path): ...
def test_pre_change_payload_replays_unchanged():
    """A RecoveryResolution built without the new fields hashes to the digest dev computed (hard-code it, computed with
    hashlib.sha256(_canonical(res.model_dump(mode='json'))) on dev) and replays its stored receipt."""
async def test_reviewed_route_unavailable_is_refused_at_decision(tmp_path): ...
async def test_reviewed_decision_refused_when_budget_spent(tmp_path): ...
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
def test_recovery_resolution_new_fields_default_empty(): ...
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


- Task: TASK-6595
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: f007e656c4a8cf8eb274b9fd5c9e0420b00e0181
- Closed at (UTC): 2026-12-19T01:40:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 215s · Tokens: 3360160 in / 13967 out |
