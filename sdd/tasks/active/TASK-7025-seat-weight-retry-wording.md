# TASK-7025: State that retries apply the zero-weight rule per seat kind

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-7019
**Assigned-to**: unassigned
**Discovered-from**: `issue:b43c4f59d5f0`

## Context

The `RosterSeat` docstring and the `weight` comment in `examples/sdd-coder-mcp.yaml` say that a seat with
`weight: 0` serves only when no healthy eligible seat of positive weight remains. That is true for planning.
A **retry** applies the rule per seat kind: `ExecutionPool.select_free_seat` is called for one `kind`
(`"mcp"` or `"native"`) with `any_kind_positive=False`, so a zero-weight MCP seat can be picked for a retry
while a positive-weight native seat is free (and the other way round). The behaviour is intended; only the
wording is incomplete. Spec Module 15.

## Scope

**Ladder**: R6 · reuses `ExecutionPool.select_free_seat` (`pool.py:616`, read-only reference) · est. 4 LOC

- Two sentences of documentation, one test that pins the wording.

**NOT in scope**: any behaviour of the pool, the assigner or the retry ladder; `pool.py`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `RosterSeat` docstring |
| `examples/sdd-coder-mcp.yaml` | MODIFY | `weight` comment |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` | MODIFY | wording test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new import. `test_models.py` imports from `parrot.flows.dev_loop.sdd_coder.models`; use `Path(__file__)` to
locate the example file (add `from pathlib import Path` only if the module lacks it).

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:176` — `class RosterSeat(BaseModel)`; the docstring's last paragraph (lines 182-187):
  ```
  `weight` is the seat's relative share of admitted attempts inside its
  reservation ring (strong or standard): with weights 3 and 1 and both seats
  healthy and free, the first takes three attempts for each one of the second.
  A `weight` of 0 makes the seat a last resort, used only when no healthy
  eligible seat of positive weight remains. A busy positive seat does remain:
  the work waits or is deferred instead of spilling onto a zero-weight seat.
  ```
- `examples/sdd-coder-mcp.yaml:79-81` — the comment lines
  ```
        #   `weight: 0` keeps the seat as a last resort: it serves only when no healthy eligible seat
        #   with a positive weight remains (suspended, probe-failed or already tried). A positive seat
        #   that is merely busy still counts: the retry waits, or the plan defers the task.
  ```
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:616` — `async def select_free_seat(self, *, kind: SeatKind, tried_seats: Set[str], eligible_labels: Optional[Set[str]] = None, wait: bool = False, busy_labels: AbstractSet[str] = frozenset(), any_kind_positive: bool = False) -> Optional[RosterSeat]:` (the fact being documented; not edited).

### Does NOT Exist

- A roster option that makes retries compare weights across kinds — none exists and none is added.
- `RosterSeat.last_resort` — the only field is `weight`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py", "action": "MODIFY"},
    {"path": "examples/sdd-coder-mcp.yaml", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterSeat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`

```python
# anchor: `    eligible seat of positive weight remains. A busy positive seat does remain:`
# (verified: models.py:186, occurrences: 1). AFTER the paragraph's last line
# (`    the work waits or is deferred instead of spilling onto a zero-weight seat.`) add, inside the docstring:
    A retry applies this rule per seat kind: it compares only seats of the kind it
    is selecting (MCP or native), so a zero-weight MCP seat can serve a retry while
    a positive-weight native seat is free, and the other way round.
```

### MODIFY `examples/sdd-coder-mcp.yaml`

```yaml
# anchor: `      #   that is merely busy still counts: the retry waits, or the plan defers the task.`
# (verified: sdd-coder-mcp.yaml:81, occurrences: 1). AFTER it insert two comment lines with the same indentation:
      #   A retry applies this rule per seat kind (MCP or native): a zero-weight MCP seat can serve a
      #   retry while a positive-weight native seat is free, and the other way round.
```

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py`

```python
def test_roster_seat_docstring_states_per_kind_rule() -> None:
    """FEAT-1107 AC19: the zero-weight guarantee is documented as per seat kind for retries."""
    from pathlib import Path

    from parrot.flows.dev_loop.sdd_coder.models import RosterSeat

    assert "per seat kind" in " ".join((RosterSeat.__doc__ or "").split())
    example = next(
        parent / "examples" / "sdd-coder-mcp.yaml"
        for parent in Path(__file__).resolve().parents
        if (parent / "examples" / "sdd-coder-mcp.yaml").is_file()
    )
    assert "per seat kind" in " ".join(example.read_text(encoding="utf-8").replace("#", " ").split())
```

### Steps (in order)

1. Edit the docstring and the comment. 2. Add the test. 3. Run the Validation Commands; the YAML must still
   parse (`test_roster.py` loads the shipped example).

### FILL IN checklist

- [ ] None. Keep the comment lines inside the existing comment block (same leading spaces and `#`).

## Acceptance Criteria

Covers: AC19

- [ ] The `RosterSeat` docstring and the `weight` comment of the example both state that a retry applies the zero-weight rule per seat kind.
- [ ] No behaviour changes; `examples/sdd-coder-mcp.yaml` still loads.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_roster_seat_docstring_states_per_kind_rule` | `test_models.py` | wording present in both places |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the three listed files.

## Completion Note

*(filled at close)*
