# TASK-7026: Keep accepted utility spend in a host-only reservation file

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-7019
**Assigned-to**: unassigned
**Discovered-from**: `issue:dc28521aafa3`

## Context

A paid log-condensation attempt is funded by a measured allowance. Accepted reservations are summed only in the
coder-feedback ledger (`CoderFeedbackStore.reserve_utility_exposure`), and that ledger lives where a worker
sandbox can write. Removing reservation events from it restores the allowance, so the same savings can be spent
again. The baseline itself is already read from a folder worker sandboxes cannot write
(`resolve_utility_baseline_dir`, commit 222bf160a8). This task keeps the accepted exposure in that same folder
and makes the engine refuse a paid attempt that file does not accept. Spec Module 16.

## Scope

**Ladder**: R7 · reuses `resolve_utility_baseline_dir` (`utility_baseline.py:54`) · est. 45 LOC

- New function `reserve_host_exposure` in `utility_baseline.py`.
- One call in `SddCoderEngine._reserve_utility_budget`, before the ledger reservation.
- The `condense_env` test fixture creates its baseline folder.

**NOT in scope**: `CoderFeedbackStore.reserve_utility_exposure` and the ledger replay (unchanged, still
authoritative for `already_started`); `_price_utility_exposure`; `scripts/sdd/token_audit.py`; any cleanup or
rotation of the reservation file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py` | MODIFY | add `reserve_host_exposure` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | import + call in `_reserve_utility_budget` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_utility_baseline.py` | MODIFY | two unit tests |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` | MODIFY | fixture folder; one engine test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `utility_baseline.py` currently imports only: `from pathlib import Path`, `from typing import List, Literal, Optional`,
  `from pydantic import BaseModel, ConfigDict, Field`, `from parrot.flows.dev_loop.sdd_coder.telemetry import resolve_main_checkout`.
  `json`, `os` and `fcntl` are NOT imported there yet — this task adds them.
- `engine.py:193-197`:
  ```python
  from parrot.flows.dev_loop.sdd_coder.utility_baseline import (
      UtilityBaseline,
      UtilityUsageRow,
      resolve_utility_baseline_dir,
  )
  ```
  `engine.py` already imports `asyncio`.
- `test_utility_baseline.py:11-12` imports `_price_utility_exposure, _UtilityFallback` from the engine and
  `resolve_utility_baseline_dir` from `utility_baseline`; it already imports `json`, `Path`, `pytest`.
- `test_toolkit.py` refers to the engine module as `engine_module` and already imports `Path`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py:54` — `def resolve_utility_baseline_dir(worktree_base_path: str) -> Optional[Path]:` (last function of the file).
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4195` — `async def _reserve_utility_budget(self, ctx: _FeatureCtx, execution_id: str, action_id: str, backend: str, model: str, request: str) -> None:`. Its body (line numbers move after the upstream tasks; use the text):
  ```python
          self._require_execution_owns(ctx, execution_id)
          if self._utility_baseline_dir is None:
              raise _UtilityFallback("budget_unverified")
          feature_id = self._executions[execution_id].feature_id
          exposure, allowance = await asyncio.to_thread(
              _price_utility_exposure, self._utility_baseline_dir, feature_id, backend, model, request
          )
          try:
              reservation = UtilityReservation(
  ```
- `engine.py` — `class _UtilityFallback(Exception)` constructed as `_UtilityFallback("<reason>")`, attribute `.reason`.
- `engine.py:1210` — `self._utility_baseline_dir: Optional[Path] = resolve_utility_baseline_dir(self._base_path)`.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py:1233` — fixture `condense_env`; inside it `new_engine()` contains the line
  `        engine._utility_baseline_dir = tmp_path / "baselines"  # noqa: SLF001 -- budget present, price stubbed`
  (line 1271; the folder is never created today). The fixture stubs `_price_utility_exposure` to return `(1_000, 9_000_000)`.
- `test_toolkit.py:1295` — `async def _begin(env, engine=None) -> None`; `test_toolkit.py:1305` — `async def _condense(env, action: int, handle: str = "validation-handle", execution_id: str | None = None)`; a refused paid attempt returns `result.data == {"outcome": "fallback", "reason": "budget_unverified"}` (see `test_missing_spend_baseline_is_unverified_and_spends_nothing`, line 1429). `env.provider.calls` lists provider requests.
- The fixture's feature id is `FEAT-549` (`conftest.py` `FEATURE_ID`); read it at run time as `env.engine._executions[env.execution_id].feature_id`.

### Does NOT Exist

- `utility_baseline.reserve_host_exposure` — created by this task.
- Any `*.reservations.jsonl` reader or writer elsewhere in the repository.
- `CoderFeedbackStore.reserve_host_exposure` — the ledger store is not touched.
- `fcntl` on non-POSIX hosts — import it optionally, as `parrot/flows/dev_loop/test_scope/report.py:23-26` does.
- A `mkdir` of the baseline folder in production code — a missing folder must fail closed.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_utility_baseline.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py#resolve_utility_baseline_dir",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reserve_utility_budget"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py`

```python
# 1. Imports. anchor: `from pathlib import Path` (verified: utility_baseline.py:10, occurrences: 1).
#    Add `import json` and `import os` ABOVE it (stdlib block), and after the `parrot...telemetry` import add:
try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX hosts
    fcntl = None  # type: ignore[assignment]

# 2. Append at the END of the file:
def reserve_host_exposure(
    folder: Path,
    feature_id: str,
    execution_id: str,
    action_id: str,
    exposure_microusd: int,
    allowance_microusd: int,
) -> bool:
    """Debit one action's exposure in ``<folder>/<feature_id>.reservations.jsonl``.

    The file lives in the baseline folder, which worker sandboxes cannot write, so removing ledger
    events does not restore the allowance. Rows are replayed under an exclusive file lock; only an
    accepted action is appended, and a repeated action is accepted without a second debit.
    Blocking: call it through ``asyncio.to_thread``.

    Args:
        folder: The trusted baseline folder.
        feature_id: Feature whose allowance is debited; must be a plain file name.
        execution_id: The owning execution.
        action_id: The action being paid for.
        exposure_microusd: Worst-case cost of the attempt.
        allowance_microusd: Measured savings of the feature.

    Returns:
        ``True`` if the action is accepted, ``False`` if the remaining allowance does not cover it.

    Raises:
        OSError: the file cannot be opened, read or written.
        ValueError: invalid arguments or a corrupt row.
    """
    if not feature_id or Path(feature_id).name != feature_id or exposure_microusd < 0 or allowance_microusd < 0:
        raise ValueError("invalid host reservation")
    with open(folder / f"{feature_id}.reservations.jsonl", "a+", encoding="utf-8") as handle:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        spent = 0
        for line in handle.read().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if row["execution_id"] == execution_id and row["action_id"] == action_id:
                    return True
                spent += int(row["exposure_microusd"])
            except (KeyError, TypeError) as exc:
                raise ValueError("corrupt host reservation row") from exc
        if spent + exposure_microusd > allowance_microusd:
            return False
        row = {"execution_id": execution_id, "action_id": action_id, "exposure_microusd": exposure_microusd}
        handle.write(json.dumps(row, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return True
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# 1. anchor: `    UtilityUsageRow,` (verified: engine.py:195, inside the utility_baseline import block).
#    Insert AFTER it:
    reserve_host_exposure,

# 2. anchor: `            _price_utility_exposure, self._utility_baseline_dir, feature_id, backend, model, request`
#    (verified: engine.py:4221, occurrences: 1). AFTER the `        )` that closes that statement and BEFORE
#    the `        try:` that builds `UtilityReservation`, insert:
        try:
            accepted = await asyncio.to_thread(
                reserve_host_exposure,
                self._utility_baseline_dir,
                feature_id,
                execution_id,
                action_id,
                exposure,
                allowance,
            )
        except (OSError, ValueError):
            raise _UtilityFallback("budget_unverified") from None
        if not accepted:
            raise _UtilityFallback("budget_unverified")
```

Also add one sentence to the `_reserve_utility_budget` docstring, after the paragraph that ends
`cannot reserve the same savings.`: `The exposure is first debited in the host reservation file, which worker
sandboxes cannot write.`

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_utility_baseline.py`

```python
# extend the existing import (line 12):
from parrot.flows.dev_loop.sdd_coder.utility_baseline import reserve_host_exposure, resolve_utility_baseline_dir


def test_reserve_host_exposure_arbitrates(tmp_path: Path) -> None:
    """FEAT-1107 AC20: accepted exposure is summed in the host file; a repeated action is not debited twice."""
    assert reserve_host_exposure(tmp_path, "FEAT-1107", "exec", "a", 60, 100) is True
    assert reserve_host_exposure(tmp_path, "FEAT-1107", "exec", "b", 60, 100) is False
    assert reserve_host_exposure(tmp_path, "FEAT-1107", "exec", "a", 60, 100) is True
    assert reserve_host_exposure(tmp_path, "FEAT-1107", "exec", "c", 40, 100) is True
    rows = [json.loads(line) for line in (tmp_path / "FEAT-1107.reservations.jsonl").read_text().splitlines()]
    assert [row["action_id"] for row in rows] == ["a", "c"]


def test_reserve_host_exposure_fails_closed(tmp_path: Path) -> None:
    """A missing folder, a corrupt row and a path-like feature id are errors, never an acceptance."""
    with pytest.raises(OSError):
        reserve_host_exposure(tmp_path / "missing", "FEAT-1107", "exec", "a", 1, 100)
    (tmp_path / "FEAT-1107.reservations.jsonl").write_text("not json\n")
    with pytest.raises(ValueError):
        reserve_host_exposure(tmp_path, "FEAT-1107", "exec", "a", 1, 100)
    with pytest.raises(ValueError):
        reserve_host_exposure(tmp_path, "../FEAT-1107", "exec", "a", 1, 100)
```

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py`

```python
# 1. anchor: `        engine._utility_baseline_dir = tmp_path / "baselines"  # noqa: SLF001 -- budget present, price stubbed`
#    (verified: test_toolkit.py:1271, occurrences: 1). Insert AFTER it:
        engine._utility_baseline_dir.mkdir(exist_ok=True)  # noqa: SLF001

# 2. New test, placed after `test_missing_spend_baseline_is_unverified_and_spends_nothing`:
async def test_removed_ledger_reservations_do_not_restore_allowance(condense_env) -> None:
    """FEAT-1107 AC20: the host file refuses spend the (empty) ledger alone would accept."""
    from parrot.flows.dev_loop.sdd_coder.utility_baseline import reserve_host_exposure

    env = condense_env
    await _begin(env)
    feature_id = env.engine._executions[env.execution_id].feature_id  # noqa: SLF001
    folder = env.engine._utility_baseline_dir  # noqa: SLF001
    # The whole stubbed allowance (9_000_000) was already spent; its ledger events are gone.
    assert reserve_host_exposure(folder, feature_id, "earlier-execution", "earlier-action", 9_000_000, 9_000_000)

    result = await _condense(env, 41)

    assert result.data == {"outcome": "fallback", "reason": "budget_unverified"}
    assert env.provider.calls == []
    assert not env.engine._executions[env.execution_id].is_busy(env.seat)  # noqa: SLF001
```

### Steps (in order)

1. `utility_baseline.py`. 2. `engine.py` (import, call, docstring sentence). 3. Fixture line in `test_toolkit.py`
   — without it every paid-attempt test of that file falls back with `budget_unverified`. 4. The three tests.
5. Run the Validation Commands.

### FILL IN checklist

- [ ] If action number `41` is already used by another `_condense(env, 41)` call in `test_toolkit.py`, pick an unused integer — bounded by AC20 (the test needs a fresh action).

## Acceptance Criteria

Covers: AC20

- [ ] `reserve_host_exposure` sums accepted exposure per feature file, refuses an exposure over the allowance, accepts a repeated action without a second row, and raises on a missing folder or corrupt row.
- [ ] `_reserve_utility_budget` raises `_UtilityFallback("budget_unverified")` when the host file refuses or cannot be used, before any ledger reservation and before any provider call.
- [ ] A paid attempt is refused when the host file already holds the allowance while the ledger holds no reservation.
- [ ] Every existing test of `test_toolkit.py` still passes (replayed actions keep their current outcomes).
- [ ] `ruff check` is clean on `utility_baseline.py` and `engine.py`.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_utility_baseline.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_reserve_host_exposure_arbitrates` | `test_utility_baseline.py` | second reservation over the allowance is refused; repeat not debited |
| `test_reserve_host_exposure_fails_closed` | `test_utility_baseline.py` | `OSError` / `ValueError` |
| `test_removed_ledger_reservations_do_not_restore_allowance` | `test_toolkit.py` | engine falls back with `budget_unverified`, no provider call |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the four listed files. Do not add a `mkdir` to
production code and do not change `CoderFeedbackStore`. The protection only holds when the engine process runs
outside the worker sandbox (spec §7); do not try to enforce that here.

## Completion Note

*(filled at close)*
