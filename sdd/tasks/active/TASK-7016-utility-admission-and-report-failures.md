# TASK-7016: Release the utility seat on cancellation; map ledger failures of the feedback report

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-7015
**Assigned-to**: unassigned
**Discovered-from**: `issue:27f554c8665a`
**Discovered-from**: `issue:3c393ee3dd3d`

## Context

Two small failure-path defects of the FEAT-1048 utility seat (spec Module 7):

1. `SddCoderEngine._admit_utility_client` admits a pool reservation and then creates the provider client in
   a thread. A `CancelledError` during that call is not an `Exception`, so it escapes the `except Exception`
   block, `pool.release` never runs and the cheap seat stays busy for the rest of the execution.
2. `SddCoderEngine.feedback_report` lets `UtilityCallError` and `OSError` from the ledger escape; the MCP
   tool then answers `internal_error`, while the spec and wiki promise `evidence_persistence_failed`.

## Scope

**Ladder**: R6 · reuses `ExecutionPool.release` (`pool.py:482`) · est. 12 LOC

- One `except BaseException` clause in `_admit_utility_client` that releases and re-raises.
- One `try/except` in `feedback_report`.

**NOT in scope**: `condense_validation`, the pool, `CoderReviewStore`, the toolkit.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | both failure paths |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` | MODIFY | two tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

`engine.py` already imports `asyncio`, `Path`, `CoderFeedbackStore` and `UtilityCallError` (multi-line import
from `parrot.knowledge.wiki.ledger.coder_feedback` starting at line 54) and defines `CoderFailure` (line 231).
`test_toolkit.py` refers to the engine module as `engine_module` and already uses `asyncio`, `pytest`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:231` — `class CoderFailure(Exception)`, `__init__(self, code: str, message: str, **details: Any)`; attributes `.code`, `.message`.
- `engine.py:4280` — `async def _admit_utility_client(self, pool: ExecutionPool, action_id: str) -> Optional[Tuple[RosterSeat, str, Any]]:`; the block to change:
  ```python
  try:
      client = await asyncio.to_thread(_create_utility_client, key.backend, key.model)
      if not callable(getattr(client, "ask", None)):
          raise TypeError("mapped client has no ask coroutine")
  except Exception:  # noqa: BLE001 -- an unsupported mapping is a scoped unavailable seat
      self.logger.warning(...)
      await pool.release(reservation)
      continue
  return seat, reservation, client
  ```
- `engine.py:4779` — `async def feedback_report(self, feature: str, worktree: str) -> CoderReviewReport:` with body
  ```python
  ctx = await self._resolve_feature(feature, worktree)
  store = await asyncio.to_thread(CoderFeedbackStore.from_root, Path(ctx.worktree))
  return await CoderReviewStore(store.log).report()
  ```
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:482` — `async def release(self, attempt_uid: str) -> None:`; `ExecutionPool.is_busy(seat) -> bool`.
- `engine.py:914` — module-level `def _create_utility_client(backend: str, model: str) -> Any:` (tests replace it with `monkeypatch.setattr(engine_module, "_create_utility_client", ...)`).
- Test fixture `condense_env` (`test_toolkit.py:1233`) → namespace with `engine`, `worktree`, `seat`, `execution_id`, `provider`; helpers `_begin(env)` (line 1295), `_uuid(n)` (line 996). The execution pool is `env.engine._executions[env.execution_id]`.

### Does NOT Exist

- `ExecutionPool.release_reservation` / `ExecutionPool.cancel` — the method is `release(attempt_uid)`.
- A `CoderFailure` code `ledger_read_failed` — use `evidence_persistence_failed`.
- `asyncio.shield` around the release — not needed; release directly, then re-raise.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._admit_utility_client",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.feedback_report",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#CoderFailure",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.release"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# 1. _admit_utility_client — anchor `                await pool.release(reservation)`
#    (verified: engine.py:4317, occurrences: 1 with this indentation; confirm with grep -c).
#    AFTER the existing `except Exception:` block (after its `continue`) add a second clause:
            except BaseException:
                # Cancellation (or another non-Exception) while the client was created: the seat must not stay busy.
                await pool.release(reservation)
                raise

# 2. feedback_report — anchor `        return await CoderReviewStore(store.log).report()`
#    (verified: engine.py:4783, occurrences: 1). Replace the last two body lines with:
        try:
            store = await asyncio.to_thread(CoderFeedbackStore.from_root, Path(ctx.worktree))
            return await CoderReviewStore(store.log).report()
        except (UtilityCallError, OSError) as exc:
            raise CoderFailure(
                "evidence_persistence_failed",
                f"the coder feedback ledger could not be read ({type(exc).__name__})",
            ) from exc
```

**Why**: `except BaseException` placed after `except Exception` only sees what the first clause does not
catch, so the "unsupported mapping → skip the seat" behaviour is unchanged. The failure message names the
exception type only, never ledger content.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py`

Append after `test_cancellation_records_terminal_fallback_and_releases`:

```python
async def test_cancelled_utility_admission_releases_seat(condense_env, monkeypatch) -> None:
    """FEAT-1107 AC8: a cancellation while the client is created must not leak the seat."""
    env = condense_env
    await _begin(env)

    def cancelled(backend: str, model: str):
        raise asyncio.CancelledError()

    monkeypatch.setattr(engine_module, "_create_utility_client", cancelled)
    pool = env.engine._executions[env.execution_id]  # noqa: SLF001

    with pytest.raises(asyncio.CancelledError):
        await env.engine._admit_utility_client(pool, _uuid(40))  # noqa: SLF001

    assert not pool.is_busy(env.seat)


async def test_feedback_report_maps_ledger_failure(condense_env, monkeypatch) -> None:
    """FEAT-1107 AC9: a ledger read failure is `evidence_persistence_failed`, not `internal_error`."""
    env = condense_env

    async def broken(self):
        raise OSError("ledger unreadable")

    monkeypatch.setattr(engine_module.CoderReviewStore, "report", broken)

    with pytest.raises(engine_module.CoderFailure) as excinfo:
        await env.engine.feedback_report("demo", str(env.worktree))
    assert excinfo.value.code == "evidence_persistence_failed"
```

### Steps (in order)

1. Apply both source edits. 2. Add the tests. 3. Run the Validation Commands.

### FILL IN checklist

- [ ] If `CoderReviewStore` is not an attribute of the engine module under that name, patch it where
  `engine.py` imports it from (read the import near the top of `engine.py`) — bounded by AC9.

## Acceptance Criteria

Covers: AC8, AC9

- [ ] After a `CancelledError` during client creation the cheap seat is not busy and the error propagates.
- [ ] `feedback_report` raises `CoderFailure("evidence_persistence_failed", ...)` for `OSError` and `UtilityCallError`.
- [ ] `ruff check` is clean on `engine.py`.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_cancelled_utility_admission_releases_seat` | `test_toolkit.py` | seat free, error propagates |
| `test_feedback_report_maps_ledger_failure` | `test_toolkit.py` | failure code |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the two listed files.

## Completion Note

*(filled at close)*
