# TASK-7017: Cross-process candidate arbitration and FEAT-1048 cleanup

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-7016
**Assigned-to**: unassigned
**Discovered-from**: `issue:5fdd060776ee`
**Discovered-from**: `issue:f6508276f902`

## Context

Spec Module 8 — one behaviour fix and four cleanups left by FEAT-1048:

1. **Candidate arbitration.** `CoderFeedbackStore.record_candidate` serializes "look up duplicate, then
   append" with an asyncio lock, which only works inside one process. Two processes reusing one action ID
   with different content both append; replay keeps the first row, so the second caller gets a receipt
   instead of `observation_conflict`. Utility call receipts and reservations already re-read after
   appending; candidates must do the same.
2. `UtilityCandidate` re-implements `_canonical_uuid_text` and `_utility_action_digest` inline.
3. `models.py` has two identical `_action_uuid` validators.
4. `SddCoderEngine._utility_action_locks` grows forever.
5. `test_toolkit.py` has an ASYNC110 polling loop.

The fifth item of the cleanup issue — a stale sentence in the worker prompt — is **not** part of this task:
every copy lives under `.claude/`, `.agents/` or `.codex/`, which a coder seat cannot write (spec Non-Goals).

## Scope

**Ladder**: R6 · reuses `_read_candidates` (`coder_feedback.py:617`) · est. 20 LOC

**NOT in scope**: any prompt or agent-definition file; the reservation and call-receipt code paths;
`condense_validation` logic.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | re-read after append; reuse the two helpers |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | one `_action_uuid` validator |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | drop idle utility locks in `end_execution` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` | MODIFY | arbitration test |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` | MODIFY | lock test; ASYNC110 fix |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` | MODIFY | validator test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new import in any source file. `models.py` already has `from uuid import UUID` (line 11) and
`from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator` (line 13).

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:159` — `def _canonical_uuid_text(value: str) -> str:` (raises `ValueError("must be a UUID")`).
- `coder_feedback.py:167` — `def _utility_action_digest(category: str, execution_id: str, action_id: str) -> str:` (24 hex chars of `sha256(json.dumps([category, execution_id, action_id], ensure_ascii=True))`).
- `coder_feedback.py:104` — `class UtilityCandidate(BaseModel)`; its validator `_canonical_uuid` (line ~121) repeats `_canonical_uuid_text`; its `subject()` (line ~129) repeats the digest with `UTILITY_CANDIDATE_CATEGORY` and returns `f"utility-candidate:{digest}"`.
- `coder_feedback.py:331` — `async def record_candidate(self, candidate: UtilityCandidate) -> CoderFeedbackReceipt:`; it holds `_utility_candidate_lock(self.log.path)`, reads with `await asyncio.to_thread(self._read_candidates)`, appends with `await append_durably(self.log, event)` (line 377) and raises `UtilityCandidateError(code, message)` with codes `observation_conflict` / `evidence_persistence_failed`.
- `coder_feedback.py:617` — `def _read_candidates(self) -> dict[str, UtilityCandidate]:` (first valid row per subject wins; raises `OSError` on storage failure).
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:970` — `class CoderRecordCandidateArgs(CoderPlanArgs)`: `action_id: str`, `action`, `origin`, validator `_action_uuid` (line 977); `models.py:982` — `class CoderCondenseValidationArgs(CoderPlanArgs)`: `action_id: str`, `bg_handle`, validator `_action_uuid` (line 990). Both validators are `return str(UUID(value))`.
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1147` — `self._utility_action_locks: Dict[Tuple[str, str], asyncio.Lock] = {}`; created at line 4409 with key `(start.execution_id, start.action_id)`.
- `engine.py:1639` — `async def end_execution(self, execution_id: str) -> "ExecutionPoolView":`; after the busy checks it runs `await pool.close()` followed by a `for branch in [...]: self._branch_attempts.pop(branch, None)` loop.
- Tests: `test_feedback.py` fixture `store: CoderFeedbackStore`, helper `_candidate(**override)`, model test `test_candidate_reused_action_id_with_other_content_is_a_conflict` (line 1322). `test_toolkit.py`: `condense_env`, `_begin(env)`, `_condense(env, action)`, `_uuid(n)`, class `_Provider` (line 1202) whose `ask` appends to `self.calls` and then sleeps `self.delay`; the ASYNC110 loop is in `test_cancellation_records_terminal_fallback_and_releases` (line 1489).

### Does NOT Exist

- A cross-process file lock for candidates — do not add one; the ledger order is the arbiter.
- `CoderFeedbackStore.candidate_state()` — use `_read_candidates`.
- `SddCoderEngine._prune_utility_locks` — no new method is declared by the spec; do the pruning inline.
- `_ActionScopedArgs` — this task creates it (private base in `models.py`).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#CoderFeedbackStore.record_candidate",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#CoderFeedbackStore._read_candidates",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#_canonical_uuid_text",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#_utility_action_digest",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderRecordCandidateArgs",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderCondenseValidationArgs",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.end_execution"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py`

```python
# 1. UtilityCandidate._canonical_uuid body becomes:
        return _canonical_uuid_text(value)
# 2. UtilityCandidate.subject body becomes:
        return f"utility-candidate:{_utility_action_digest(UTILITY_CANDIDATE_CATEGORY, self.execution_id, self.action_id)}"
#    (both helpers are defined later in the module; they are resolved when the method runs.)

# 3. record_candidate — anchor `                await append_durably(self.log, event)`
#    (verified: coder_feedback.py:377; grep -c gives the count with this exact 16-space indentation —
#    if it is > 1, use the occurrence inside `record_candidate`, the one followed by
#    `"evidence_persistence_failed", "utility candidate could not be appended"`).
#    AFTER that try/except block, still inside `async with _utility_candidate_lock(...)`, add:
            try:
                winner = (await asyncio.to_thread(self._read_candidates)).get(subject)
            except OSError as error:
                raise UtilityCandidateError(
                    "evidence_persistence_failed", "utility candidate ledger could not be read"
                ) from error
            if winner != candidate:
                # Another process appended this action ID first with other content: its row wins on replay.
                raise UtilityCandidateError(
                    "observation_conflict", "action ID was already recorded with different content"
                )
# 4. In the docstring replace the sentence about "store instances in the same process" with: the lock covers one
#    process; across processes the first row in ledger order wins and the other writer is refused after re-reading.
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`

```python
# anchor: `    def _action_uuid(cls, value: str) -> str:` — occurrences: 2 (verified: models.py:977 and :990).
# Disambiguation: the first is inside `class CoderRecordCandidateArgs(CoderPlanArgs):`, the second inside
# `class CoderCondenseValidationArgs(CoderPlanArgs):`. Insert BEFORE `class CoderRecordCandidateArgs`:
class _ActionScopedArgs(CoderPlanArgs):
    """Arguments of a tool keyed by a worker-generated action UUID."""

    action_id: str

    @field_validator("action_id")
    @classmethod
    def _action_uuid(cls, value: str) -> str:
        """Normalize the action identifier for replay."""
        return str(UUID(value))
# Then make both classes inherit `_ActionScopedArgs` and delete their own `action_id: str` line and their
# `_action_uuid` validator (decorators included). Keep every other field and the docstrings.
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# In end_execution, directly AFTER the line `        await pool.close()` (grep -c inside the file; use the one in
# `end_execution`, the line before `for branch in [b for b, known in self._branch_attempts.items() ...`):
        for key in [k for k, lock in self._utility_action_locks.items() if k[0] == execution_id and not lock.locked()]:
            self._utility_action_locks.pop(key, None)
```

**Why**: the durable started receipt, not this lock, is what prevents a second paid attempt, so dropping an
idle lock of a closed execution is safe. A lock that is still held is left alone.

### MODIFY tests

```python
# test_feedback.py — after test_candidate_reused_action_id_with_other_content_is_a_conflict:
async def test_candidate_conflict_across_processes(store: CoderFeedbackStore, monkeypatch) -> None:
    """FEAT-1107 AC11: a writer that missed another process's row is refused after re-reading."""
    await store.record_candidate(_candidate())
    real = store._read_candidates
    stale = iter([{}])  # the first lookup behaves like a read taken before the other process appended

    monkeypatch.setattr(store, "_read_candidates", lambda: next(stale, None) if stale.__length_hint__() else real())
    with pytest.raises(UtilityCandidateError) as info:
        await store.record_candidate(_candidate(action="run_tests"))
    assert info.value.code == "observation_conflict"

# test_toolkit.py — new test:
async def test_end_execution_drops_idle_utility_locks(condense_env) -> None:
    """FEAT-1107 AC10: utility action locks do not outlive their execution."""
    env = condense_env
    await _begin(env)
    await _condense(env, 41)
    assert any(key[0] == env.execution_id for key in env.engine._utility_action_locks)  # noqa: SLF001
    await env.engine.end_execution(env.execution_id)
    assert not any(key[0] == env.execution_id for key in env.engine._utility_action_locks)  # noqa: SLF001

# test_toolkit.py — ASYNC110: in `_Provider.__init__` add `self.called = asyncio.Event()`, in `_Provider.ask`
# add `self.called.set()` right after `self.calls.append(kwargs)`, and replace the loop
#     while not env.provider.calls:
#         await asyncio.sleep(0.01)
# with
#     await asyncio.wait_for(env.provider.called.wait(), timeout=10)

# test_models.py — new test:
def test_action_scoped_args_share_one_validator() -> None:
    """FEAT-1107 AC12: both action-keyed argument models normalize the UUID through one validator."""
    from parrot.flows.dev_loop.sdd_coder import models

    spelled = "0000000000000000000000000000002A"
    for cls, extra in (
        (models.CoderRecordCandidateArgs, {"action": "lint_fix", "origin": "self"}),
        (models.CoderCondenseValidationArgs, {"bg_handle": "h"}),
    ):
        assert issubclass(cls, models._ActionScopedArgs)
        assert "_action_uuid" not in vars(cls)
        args = cls(feature="demo", worktree="/abs/wt", action_id=spelled, **extra)
        assert args.action_id == "00000000-0000-0000-0000-00000000002a"
```

### Steps (in order)

1. `coder_feedback.py` (helpers reuse first, then the re-read). 2. `models.py`. 3. `engine.py`.
4. Tests. 5. `ruff check --select ASYNC110 packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` must print no finding.

### FILL IN checklist

- [ ] The monkeypatched `_read_candidates` in the arbitration test: write it as a small closure with a call
  counter (first call returns `{}`, later calls return `real()`) if the one-liner above is unclear — bounded
  by AC11: the second writer's first lookup must miss and its re-read must see the other row.
- [ ] `CoderPlanArgs` required fields: read the class in `models.py` and pass valid values in the models test
  (`feature`, `worktree`, and `execution_id` if it is required) — bounded by AC12.
- [ ] If `end_execution` refuses in the lock test because the execution is busy, settle the condensation
  first (it is awaited, so it should already be terminal) — do not weaken the final assertion.
- [ ] If a schema snapshot test fails only because `action_id` moved before the other fields, update the
  snapshot; the field set must be identical.

## Acceptance Criteria

Covers: AC10, AC11, AC12

- [ ] `record_candidate` raises `observation_conflict` when the first row of its subject in the ledger differs after its own append.
- [ ] `UtilityCandidate` calls `_canonical_uuid_text` and `_utility_action_digest`; `models.py` defines `_action_uuid` once.
- [ ] After `end_execution`, no unlocked utility action lock of that execution remains.
- [ ] `ruff check --select ASYNC110` reports nothing for `test_toolkit.py`; `ruff check` is clean on the three source files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_candidate_conflict_across_processes` | `test_feedback.py` | conflict after re-read |
| `test_end_execution_drops_idle_utility_locks` | `test_toolkit.py` | lock map pruned |
| `test_action_scoped_args_share_one_validator` | `test_models.py` | single validator |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the six listed files. Never edit a file under
`.claude/`, `.agents/` or `.codex/`.

## Completion Note

*(filled at close)*
