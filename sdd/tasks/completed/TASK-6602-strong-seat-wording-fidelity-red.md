# TASK-6602: Routing wording, the strong_seat_unavailable token and the fidelity-violation red test

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6601
**Assigned-to**: unassigned
**Discovered-from**: `issue:882cc020e330`
**Discovered-from**: `issue:ccabb38def33`
**Discovered-from**: `issue:bb48e32ffe15`

---

## Context

Spec §1 H, §2 M9. Four texts describe the pre-FEAT-987/1040 retry rule; a standard task that spent its strong set gets
`standard_seat_unavailable` ("no plain seat", FEAT-987); `test_fidelity_violation_escalates_standard_task` is red on dev.
Spec decision: the FEAT-1039 hold wins; escalation applies to the reviewed replacement.

---

## Scope

**Ladder**: R6 · reuses `_escalates` (engine.py:2493), `_reviewed_seed` (engine.py:4175), `is_strong_seat` (roster.py:257) · est. 35 LOC + tests

- Rewrite the four texts. On dev: engine.py:5366-5367 `_select_native_retry_seat` "the caller emits the explicit
  `complex_model_unavailable` block" (silent that standard tasks never get here); engine.py:5399-5400 `_select_retry_seat`
  "`None` means unrestricted (standard classification)"; engine.py:5631-5633 "plain seats for standard"; roster.py:293-300
  `eligible_seats` covers only complex/unknown and says `_eligible_retry_labels` "derives its restricted retry set from right here".
- `_run_task_attempts`: standard task, no strong MCP seat left → `strong_seat_unavailable: no strong MCP seat left to
  escalate <task>` (diagnostic token only). Complex/unknown keep both `complex_model_unavailable` texts.
- New `_reviewed_escalation`, called once in `_run_attempt`: a reviewed `redispatch` from a plain to a strong seat is an
  escalation (without it the replacement is refused; see Implementation Notes).
- Tests: new token (`test_standard_failure_has_no_native_handoff`); hold → `redispatch` → strong replacement (fidelity test).

**NOT in scope**: guidance copies (TASK-6593); escalation after a `discard` (a design decision: nothing records the
failed plain seat); the fidelity text in held diagnostics; a redispatch onto a native strong seat (engine.py:2728-2734);
the FEAT-987 `standard_seat_unavailable` codes at engine.py:2240, :2730, :4752.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | three texts, no_retry diagnostic, `_reviewed_escalation` + one call |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `eligible_seats` docstring |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | two tests updated |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (code identical to `fa8b022ce9`). Use these exact names.
> Line numbers are dev's; TASK-6594 to TASK-6601 shift them. Locate every edit by its anchor text.

### Verified Imports
```python
# engine.py already imports is_strong_seat and eligible_seats from parrot.flows.dev_loop.sdd_coder.roster (:140-146)
from parrot.flows.dev_loop.sdd_coder.models import RecoveryPathDisposition, RecoveryResolution  # local, like `import uuid` at :732
```

### Existing Signatures to Use
```python
async def _escalates(self, ctx, task, seat, *, execution_id: Optional[str] = None) -> bool  # engine.py:2493 (standard + plain seat + strong_models)
async def _reviewed_seed(self, ctx, task, execution_id) -> Optional[Dict[str, Any]]  # :4175 ; keys uid, seat, decision, brief, transfer (recovery.py:1284-1290)
async def _reviewed_seat(self, ctx, task, seat, pool, execution_id) -> RosterSeat  # :4192 ; redispatch -> a non-original seat in _eligible_retry_labels
async def _run_attempt(self, ctx, task, seat, *, attempt, job_id, execution_id=None, pool=None, repair_from=None, verdict=None, escalated_from: str = "")  # :4592
    # standard-on-strong refusal :4745-4756 ; seed installed :4773-4775 (writes seeded.json) ; TASK-6598 adds attempts_log
async def _select_native_retry_seat(self, pool, tried_seats, *, eligible_labels=None) -> Optional[RosterSeat]  # :5353
async def _select_retry_seat(self, pool, failed_label, tried_seats, *, eligible_labels=None) -> Optional[RosterSeat]  # :5383
async def _run_task_attempts(self, ctx, task, seat, *, job_id, execution_id=None, pool=None) -> TaskResult  # :5497
async def begin_execution(self, feature: str, worktree: str, execution_id: str) -> "ExecutionPoolView"  # :808
async def recovery_report(self, feature, worktree, task_id, execution_id, attempt_uid, cursor=None)  # :4111 ; items, cursor, report_ref, snapshot_digest, revision
async def resolve_recovery(self, feature, worktree, task_id, execution_id, attempt_uid, resolution)  # :4131 ; returns {"receipt", "replayed", "transfer"}
self.seats: List[RosterSeat]  # :613 ; ExecutionPool.seats is a property (pool.py:232)
def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool  # roster.py:257
def eligible_seats(assessment, seats, policy) -> List[RosterSeat]  # roster.py:276 ; docstring paragraph :293-300
class RecoveryResolution(BaseModel)  # models.py:570 ; repair_unsuitable added by TASK-6595, required for redispatch
def fake_builder_factory(behaviour_by_backend: dict, *, gate=None)  # :92 ; "extra" commits only the listed file (:73-81)
TestComplexityDispatchAdmission._escalation_roster(*, with_strong: bool = True) -> RosterConfig  # :1069 ; plain-a nova, plain-b google-compat, strong codex
```

### Does NOT Exist
- ~~`SddCoderEngine._reviewed_escalation`~~ — added by this task
- ~~`strong_seat_unavailable`~~ — added here as a diagnostic token; never in `ERROR_CODES` / `COMPLEXITY_ERROR_CODES`
- `escalated_from` on a reviewed replacement — attempt 1 of `_run_task_attempts` never passes it (engine.py:5530-5532)
- `EXEC_ID`, `_read_pages`, `_decision` in test_engine_dispatch.py — they live in test_delivery_recovery.py (:598, :601, :611); do not import across test modules
- a FakeDispatcher behaviour that writes an unlisted file — its docstring (:29) says "extra" does; the code does not. Patch `_consolidate`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_native_retry_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_retry_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_standard_failure_has_no_native_handoff",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#TestComplexityDispatchAdmission.test_fidelity_violation_escalates_standard_task"
  ]
}
```

---

## Implementation Notes

- **The red on dev** (node id needs `TestComplexityDispatchAdmission::`): `AssertionError: assert 1 == 2` at :1137. Result:
  `outcome='failed'`, `recovery_state='captured'`, `attempt_uid`/`snapshot_digest` set, `attempts[0].error == ''`, diagnostics
  `"\nrecovery_held: attempt <uid> left work that was retained for review (captured); it was not retried"`. Rest of the
  file: 77 passed (`test_standard_failure_has_no_native_handoff` included).
- **Cause: the FEAT-1039 hold (confirm only).** `_escalates` is True, so :5563-5569 sets `fidelity_result` and `err`;
  `_classify_and_suspend` is skipped (:5586); `_settle_unaccepted` (:5600) captures the committed `pkg/t1.py`, so the held
  return (:5611-5629) runs before the escalation code (:5631). A `fail` dispatch writes nothing (`empty`) and still
  escalates. The no-strong half is held too (checked on dev): its `outcome == "fidelity_violation"` (:1155) is also red.
- **Code facts against spec §2 M9's "discard, run again, strong seat"** (run_chunk with an execution, checked on dev):
  - After `discard` the next run uses the planned seat (builder `["nova", "nova"]`): `pending_seed` skips discard
    receipts (recovery.py:1268), so `_reviewed_seat` keeps the planned seat (:4202-4203).
  - After `redispatch`, `_reviewed_seat` picks `strong` (:2488-2490) but `_run_attempt` refuses it with
    `standard_seat_unavailable` (:4745-4756): "Reviewed candidate still awaiting dispatch", on every rerun.
  - Hence `redispatch` + `_reviewed_escalation`; injected as a wrapper on dev, the replacement merged on `strong`
    with `escalated_from == "plain-a"` (builder `["nova", "codex"]`).
- The held result never says "fidelity_violation" (`err` reaches `rec` only at :5736-5738). Probe only through pytest:
  the autouse `_hermetic_durable_root` (conftest.py:27) keeps holds out of the main checkout.

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite the four texts — *why*: issue 882cc020e330.
2. Replace the no_retry block — *why*: issue ccabb38def33.
3. Add `_reviewed_escalation` and its call — *why*: the decided escalation after review must be dispatchable.
4. Update the two tests and run the Validation Commands — *why*: issue bb48e32ffe15.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'emits the explicit `complex_model_unavailable` block instead.' engine.py) - :5367 ; AFTER it:

        Only complex/unknown tasks reach this selector: a standard task never gets a native
        handoff (FEAT-987). With ``strong_models`` set, a failed standard task escalates to a
        strong MCP seat only (FEAT-1040) and gets ``strong_seat_unavailable`` when none is left.
# occurrences: 1 (verified: grep -c 'retry through a weak seat." `None` means unrestricted (standard' engine.py) - :5399
# occurrences: 1 (verified: grep -c 'classification).' engine.py) - :5400 ; REPLACES :5399-5400:
        retry through a weak seat." With ``complexity.strong_models`` set it is the strong seats for every
        classification (FEAT-1040: a failed standard task escalates to a strong seat, never to a second
        plain one). `None` means unrestricted: a standard task with no strong models configured.
# occurrences: 1 (verified: grep -c '# FEAT-561/FEAT-987: a retry stays within attempt 1' engine.py) - :5631 ; REPLACES :5631-5633:
            # FEAT-561/FEAT-1040: with strong models set, a retry goes to a strong seat for every
            # classification (a standard task escalates, never to a second plain seat). `None`
            # means unrestricted (standard task with no strong models configured).
# occurrences: 1 (verified: grep -c 'no_retry_code = "standard_seat_unavailable" if is_standard else "complex_model_unavailable"' engine.py) - :5705
# REPLACES :5705-5709 (that line and the if/else building no_retry_error); :5710-5714 stay:
                if is_standard:  # FEAT-1050: strong set spent (FEAT-987 standard_seat_unavailable = no plain seat)
                    no_retry_error = f"strong_seat_unavailable: no strong MCP seat left to escalate {task.task_id}"
                elif remaining_seats and all(candidate.kind == "native" for candidate in remaining_seats):
                    no_retry_error = (
                        f"complex_model_unavailable: MCP-only retry ladder has no eligible seat for {task.task_id}"
                    )
                else:
                    no_retry_error = f"complex_model_unavailable: no eligible retry seat for {task.task_id}"
# occurrences: 1 (verified: grep -c 'return assessment is not None and assessment.classification == "standard"' engine.py) - :2502
# AFTER it (end of _escalates):
    async def _reviewed_escalation(
        self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *,
        execution_id: Optional[str], pool: Optional["ExecutionPool"],
    ) -> str:
        """Original seat label if a reviewed redispatch moves a standard task to a strong seat, else "" (FEAT-1050)."""
        policy = self.roster.complexity
        if not policy.strong_models or not is_strong_seat(seat, policy):
            return ""
        seed = await self._reviewed_seed(ctx, task, execution_id)
        if not seed or seed["decision"] != "redispatch" or not seed["seat"] or seed["seat"] == seat.label:
            return ""
        seats = pool.seats if pool is not None else self.seats
        original = next((s for s in seats if s.label == seed["seat"]), None)
        if original is None or not await self._escalates(ctx, task, original, execution_id=execution_id):
            return ""
        return seed["seat"]
# in _run_attempt — occurrences: 1 (verified: grep -c 'and not escalated_from' engine.py) - :4748
# BEFORE the `if (` at :4745 that opens it; keep it before the seed install at :4773 (seeded.json hides the seed):
            if not escalated_from and not repair_from:
                escalated_from = await self._reviewed_escalation(ctx, task, seat, execution_id=execution_id, pool=pool)
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'which derives its restricted retry set from right here -- resolved to the' roster.py) - :298
# REPLACES :293-300 ("This restriction MUST stay in step" ... "permanently undispatchable."). That opening phrase has
# 2 occurrences (:293, :331): edit the first, inside eligible_seats; TASK-6600 deletes the second.
    This restriction MUST stay in step with `SddCoderEngine._run_attempt`'s admission check: complex/unknown on a
    non-strong seat is refused (`complex_model_unavailable`), and so is a standard task on a strong seat
    (`standard_seat_unavailable`, FEAT-987) unless the attempt is a FEAT-1040 escalation (`escalated_from`). While this
    function was the looser of the two, every `unknown` task was planned onto a seat that dispatch refused.

    Retries use this filter only when `policy.strong_models` is empty. Otherwise `_eligible_retry_labels` returns the
    strong seats for every classification (FEAT-1040), so a failed standard task escalates to a strong seat.
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -c 'assert "standard_seat_unavailable" in task_result.diagnostics' test_engine_dispatch.py) - :1066, :1214
# REPLACES only :1066 (in test_standard_failure_has_no_native_handoff, :1039); :1214 is the dispatch refusal and stays:
        assert "strong_seat_unavailable" in task_result.diagnostics
        assert "standard_seat_unavailable" not in task_result.diagnostics
# occurrences: 1 (verified: grep -c 'async def test_fidelity_violation_escalates_standard_task(' test_engine_dispatch.py) - :1112
# REPLACES the method :1112-1156 (stop before test_complex_fidelity_violation_stays_terminal, :1158):
    async def test_fidelity_violation_escalates_standard_task(self, git_sandbox_feature, noop_probe, monkeypatch):
        """FEAT-1050: a plain seat's fidelity violation that left work is held; a reviewed redispatch escalates it."""
        import uuid
        from parrot.flows.dev_loop.sdd_coder.models import RecoveryPathDisposition, RecoveryResolution
        worktree, _fb, base, _ix = git_sandbox_feature
        fake = fake_builder_factory({"nova": "extra", "google-compat": "extra"})
        engine = SddCoderEngine(
            roster=self._escalation_roster(), probe=noop_probe, worktree_base_path=str(base), dispatcher_builder=fake
        )
        classify_calls: list = []
        # FILL IN: monkeypatch engine._classify_and_suspend with an async spy that appends its kwargs (as on dev :1123-1126)
        real_consolidate = engine._consolidate  # noqa: SLF001
        violated: list = []

        async def fidelity_once(ctx_, manager, task_, *, branch, path):
            if not violated:
                violated.append(branch)
                return TaskResult(task_id=task_.task_id, outcome="fidelity_violation", diagnostics="unexpected: x.py")
            return await real_consolidate(ctx_, manager, task_, branch=branch, path=path)

        monkeypatch.setattr(engine, "_consolidate", fidelity_once)
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        plan = await engine.plan("demo", str(worktree), execution_id=exec_id)
        planned = next(t for c in plan.chunks for t in c.tasks if t.task_id == "TASK-0001")
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
        held = (await engine.wait(job.job_id, 10)).tasks[0]
        # FILL IN: assert the hold: "failed", "captured", attempt_uid, one attempt on planned.seat_label, "recovery_held" (AC-4)
        # FILL IN: page engine.recovery_report(...) until cursor is None; resolution = RecoveryResolution(decision="redispatch",
        #          repair_unsuitable=..., reason, review_evidence, paths: reuse "pkg/t1.py", exclude the rest) (AC-5)
        out = await engine.resolve_recovery("demo", str(worktree), "TASK-0001", exec_id, held.attempt_uid, resolution)
        assert out["receipt"]["decision"] == "redispatch"
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
        replacement = (await engine.wait(job.job_id, 10)).tasks[0]
        assert replacement.outcome == "merged", replacement.diagnostics
        assert [a.seat_label for a in replacement.attempts] == ["strong"]
        assert replacement.attempts[0].escalated_from == planned.seat_label
        assert classify_calls == []
        # FILL IN: no strong seat — keep the old half (:1143-1154), always-violating _consolidate; assert the hold (AC-4)
```

### FILL IN checklist
- [ ] `_classify_and_suspend` spy and the first-half hold assertions — bounded by AC-4
- [ ] report pages + `redispatch` resolution with `repair_unsuitable` — bounded by AC-5
- [ ] no-strong half asserting the hold — bounded by AC-4

---

## Acceptance Criteria

- [ ] AC-1 The four texts state the FEAT-987/1040 rule (`_select_native_retry_seat`, `_select_retry_seat`, the retry comment in `_run_task_attempts`, roster `eligible_seats`); no behaviour change there.
- [ ] AC-2 A standard task with no strong MCP seat left gets `strong_seat_unavailable: no strong MCP seat left to escalate <task>`; complex/unknown keep both `complex_model_unavailable` texts; the token is in neither `ERROR_CODES` nor `COMPLEXITY_ERROR_CODES`; engine.py:2240, :2730, :4752 are unchanged.
- [ ] AC-3 A reviewed `redispatch` that moves a standard task from a plain seat to a strong seat runs with `escalated_from` = the original seat; no other attempt gains an `escalated_from`.
- [ ] AC-4 `test_fidelity_violation_escalates_standard_task` asserts the hold in both halves (`failed`, `captured`, one attempt) and no `_classify_and_suspend` call.
- [ ] AC-5 After the `redispatch`, the replacement merges on `strong` with `escalated_from` equal to the planned plain seat.
- [ ] AC-6 `test_standard_failure_has_no_native_handoff` asserts the new token and no `standard_seat_unavailable`; Validation Commands pass; `ruff check` is clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py (class TestComplexityDispatchAdmission)
async def test_standard_failure_has_no_native_handoff(self, git_sandbox_feature, noop_probe):
    """FEAT-987/1050: only a native strong seat left -> strong_seat_unavailable (green on dev; new assertion red)."""
async def test_fidelity_violation_escalates_standard_task(self, git_sandbox_feature, noop_probe, monkeypatch):
    """FEAT-1050: the violation is held; a reviewed redispatch runs on the strong seat. RED on dev (1 attempt, held)."""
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


- Task: TASK-6602
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: 529d41120916023039b3f7a4a7756e739ec1fee6
- Closed at (UTC): 2026-12-19T02:44:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
