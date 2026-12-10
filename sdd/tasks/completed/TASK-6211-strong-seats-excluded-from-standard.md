# TASK-6211: Exclude strong seats from standard tasks in `eligible_seats`

**Feature**: FEAT-987 — Strong models are strong-only in the sdd-coder roster
**Spec**: `sdd/specs/strong-only-seats.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2. Today `eligible_seats()` returns every seat for a `standard` task, so an expensive strong model
also runs trivial work. This task makes membership in `complexity.strong_models` exclusive at the planner: a
strong seat serves only `complex` / `unknown` tasks, a plain seat only `standard` ones.

---

## Scope

**Ladder**: R7 · reuses `eligible_seats` (`sdd_coder/roster.py:257`), `eligible_seats_for_tier` (`sdd_coder/roster.py:299`) · est. 20 LOC

- Add `is_strong_seat(seat, policy) -> bool` to `roster.py`.
- `eligible_seats`: for `standard`, return the seats for which `is_strong_seat` is false, in roster order.
- `eligible_seats_for_tier`: the `standard` and `cheap` hints return the plain seats in roster order; `complex`
  is unchanged. Remove the nested `_is_strong` closure and the `sorted(...)` call.
- Update the `eligible_seats` docstring to state the new `standard` rule.
- Tests in `test_roster.py`; fix the two tests in `test_engine_dispatch.py` that this rule breaks.

**NOT in scope**: `engine.py` and `pool.py` (TASK-6212); the YAML rosters (TASK-6213); the wiki (TASK-6214); the
existing inline `strong_keys` checks in `engine.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `is_strong_seat`; two filters |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | replace one test, add four |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | fix two tests the rule breaks |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported at the top of roster.py (lines 16-17)
from parrot.flows.dev_loop.sdd_coder.models import PlanChunk, PlannedTask, RosterConfig, RosterSeat, SeatProbeResult
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityPolicy

# test_roster.py (lines 8-10)
from parrot.flows.dev_loop.sdd_coder import ChunkAssigner, RosterConfig, RosterProbe, RosterSeat, available_seats
from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py
def eligible_seats(
    assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy
) -> List[RosterSeat]:                                   # line 257
    ...
    if assessment.classification == "standard":          # line 287
        return list(seats)                               # line 288

    strong_keys = {(sm.backend, sm.model) for sm in policy.strong_models}
    out: List[RosterSeat] = []
    for seat in seats:
        backend = "native" if seat.kind == "native" else (seat.backend or "")
        if (backend, seat.model or "") in strong_keys:
            out.append(seat)
    return out

def eligible_seats_for_tier(
    tier: str, seats: List[RosterSeat], policy: ComplexityPolicy, config: RosterConfig
) -> List[RosterSeat]:                                   # line 299
    hint = config.expert_tier_seats.get(tier, "standard")
    if hint == "complex":
        synthetic = ComplexityAssessment.model_construct(classification="complex")
        return eligible_seats(synthetic, seats, policy)
    if hint == "cheap":
        strong_keys = {(sm.backend, sm.model) for sm in policy.strong_models}

        def _is_strong(seat: RosterSeat) -> bool:        # line 320
            backend = "native" if seat.kind == "native" else (seat.backend or "")
            return (backend, seat.model or "") in strong_keys

        return sorted(seats, key=_is_strong)             # line 324
    return list(seats)                                   # line 325

# RosterSeat fields (sdd_coder/models.py:158): label, kind ("mcp" | "native"), backend, model, fallback_model, effort
# StrongModelIdentity fields (sdd_coder/complexity_models.py:83): canonical_model, backend, model, effort

# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
def _assessment(classification: str) -> ComplexityAssessment:        # line 131
def test_eligible_seats_standard_returns_all_seats_unchanged():      # line 157 — asserts the OLD rule
def test_eligible_seats_agrees_with_dispatch_admission(classification: str):   # line 224
```

### Does NOT Exist
- ~~`is_strong_seat`~~ — added by this task; the only existing form is the nested `_is_strong` closure.
- ~~`RosterSeat.strong_only`~~, ~~`RosterSeat.is_strong`~~ — no such attributes; do not add them.
- ~~`ComplexityPolicy.strong_exclusive`~~, ~~`ComplexityPolicy.is_strong()`~~ — do not exist.
- ~~`StrongModelIdentity.seat_label`~~ — identities match on `(backend, model)` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats_for_tier"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The `complex` / `unknown` branch must return exactly what it returns today (spec AC2). It may call
  `is_strong_seat`, but its result must not change.
- With an empty `strong_models` no seat is strong, so `standard` returns all seats: today's behaviour (AC3).
- `eligible_seats_for_tier` with an unknown tier falls back to the `standard` hint, as today.

### Tests this rule breaks (measured on `origin/dev` at `912fe75478` with the rule applied)
- `test_roster.py::test_eligible_seats_standard_returns_all_seats_unchanged` — asserts the old rule; replace it.
- `test_engine_dispatch.py::TestComplexityDispatchAdmission::test_all_native_remainder_hands_off_instead_of_blocking`
  (line 771) and `::test_no_eligible_seat_of_any_kind_is_unchanged` (line 834) — both build a roster in which every
  seat is strong, call `plan()` while the task is still classified `standard`, pick the task with
  `next(... if task.seat_label == "mcp")`, and only then force the classification to `complex`. Under the new rule
  the standard task is blocked at planning, so `next()` raises `StopIteration`.
- `test_engine_plan_merge.py::test_engine_merge_forwards_execution_id_after_forget_task_state` already fails on
  `origin/dev` without this change. It is not caused by this task; do not touch it.

---

## Implementation Blueprint

### Steps (in order)
1. Add `is_strong_seat` above `eligible_seats` — *why*: one definition of "strong seat" for planner and engine.
2. Change the `standard` branch of `eligible_seats` — *why*: this is the rule the feature exists for.
3. Collapse the `cheap` branch of `eligible_seats_for_tier` — *why*: once strong seats are excluded there is
   nothing left to sort; `cheap` and `standard` return the same plain seats.
4. Replace and add the tests in `test_roster.py`.
5. Fix the two `test_engine_dispatch.py` tests — *why*: they must still prove a failed strong attempt hands off /
   keeps its result; only the way they obtain a planned complex task changes.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^def eligible_seats($' roster.py)
# BEFORE — insert above `def eligible_seats(` (verified: roster.py:257)
def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:
    """Return True when `seat` is one of `policy.strong_models` (FEAT-987).

    A seat is strong when its exact `(backend, model)` pair -- `backend="native"`
    for `kind="native"` seats -- matches a configured strong-model identity. A
    strong seat serves only complex/unknown tasks; every other seat serves only
    standard tasks. Never matches a seat label or an inferred alias.

    Args:
        seat: The roster seat to test.
        policy: The complexity policy holding `strong_models`.

    Returns:
        True when the seat is a strong seat.
    """
    backend = "native" if seat.kind == "native" else (seat.backend or "")
    return any((sm.backend, sm.model) == (backend, seat.model or "") for sm in policy.strong_models)
```

```python
# occurrences: 1 (verified: grep -c '    if assessment.classification == "standard":' roster.py)
# REPLACE the two lines at roster.py:287-288
#     if assessment.classification == "standard":
#         return list(seats)
# WITH
    if assessment.classification == "standard":
        return [seat for seat in seats if not is_strong_seat(seat, policy)]
```

```python
# occurrences: 1 (verified: grep -c '        return sorted(seats, key=_is_strong)' roster.py)
# REPLACE roster.py:317-325 (from `    if hint == "cheap":` to the final `    return list(seats)`) WITH
    return [seat for seat in seats if not is_strong_seat(seat, policy)]
```
**Why this shape**: the `standard` filter is the whole feature at the planner. The `cheap` hint's strong-last sort
is removed because strong seats are no longer candidates at all. Also rewrite the first paragraph of the
`eligible_seats` docstring ("Only `standard` tasks may use any of the supplied seats...") and the `cheap` /
`standard` bullets of the `eligible_seats_for_tier` docstring to describe the new rule; keep the paragraph that
says this function must stay in step with `SddCoderEngine._run_attempt`.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` (MODIFY)
```python
# Add `is_strong_seat` to the existing import at line 9:
from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats, is_strong_seat

# REPLACE `test_eligible_seats_standard_returns_all_seats_unchanged` (line 157) with:
def test_eligible_seats_standard_excludes_strong_seats():
    """FEAT-987: a strong seat never serves a standard task; order is kept."""
    policy = ComplexityPolicy(
        strong_models=(StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),)
    )
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
        RosterSeat(label="h", kind="native", model="haiku"),
    ]
    res = eligible_seats(_assessment("standard"), seats, policy)
    assert [s.label for s in res] == ["q", "h"]


def test_eligible_seats_standard_all_seats_without_strong_models():
    """FEAT-987 AC3: an empty strong_models keeps the old behaviour."""
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
    ]
    assert eligible_seats(_assessment("standard"), seats, ComplexityPolicy()) == seats


def test_is_strong_seat_mcp_and_native():
    """FEAT-987: exact (backend, model) match; native seats match backend 'native'."""
    # FILL IN: build a policy with one MCP identity and one native identity, then assert:
    #   - the matching MCP seat and the matching native seat are strong;
    #   - a seat with the same model on another backend is NOT strong;
    #   - a seat whose LABEL equals a canonical_model but whose model differs is NOT strong.
    #   bounded by spec §3 M2 ("Never matches a label or an alias").


def test_eligible_seats_partition():
    """FEAT-987: standard and complex results are disjoint and cover every seat."""
    # FILL IN: mixed roster (2 strong, 2 plain); assert the label sets of
    #   eligible_seats(standard) and eligible_seats(complex) are disjoint and their union is all labels.


def test_eligible_seats_for_tier_plain_only():
    """FEAT-987 AC4: standard and cheap hints return plain seats; complex returns strong seats."""
    # FILL IN: RosterConfig(seats=...) with the default expert_tier_seats
    #   ({"judgment": "complex", "balanced": "standard", "templated": "cheap"}); assert the labels returned by
    #   eligible_seats_for_tier for "balanced" and "templated" are the plain seats in roster order, and for
    #   "judgment" the strong seats.
```

```python
# In `test_eligible_seats_agrees_with_dispatch_admission` (line 224) REPLACE the `admitted = ...` line with:
        admitted = is_strong_seat(seat, policy) == (classification in ("complex", "unknown"))
# and update its docstring sentence "admits a seat iff the task is `standard` or the seat's exact
# `(backend, model)` is in `strong_models`" to "admits a strong seat only for complex/unknown tasks and a plain
# seat only for standard tasks".
```
**Why**: the agreement test encodes the admission rule; after FEAT-987 the rule is symmetric.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)
```python
# FILL IN: in `test_all_native_remainder_hands_off_instead_of_blocking` (line 771) and
#   `test_no_eligible_seat_of_any_kind_is_unchanged` (line 834) the task must already be classified `complex`
#   when `engine.plan(...)` runs, so that it is planned on the strong `mcp` seat. Read how each test builds its
#   engine and how `_force_classification` (same file) rewrites a cached plan, then make the plan itself see a
#   complex assessment (for example by patching the engine's `_compute_assessment` for the duration of the
#   `plan()` call). Bounded by: do not add a plain seat to these rosters, do not weaken or remove any assertion,
#   and keep the tests' FEAT-588 docstrings.
```
**Why**: these tests are about the complex retry ladder; they only relied on the old rule to get a planned task.

### FILL IN checklist
- [ ] `test_roster.py::test_is_strong_seat_mcp_and_native` — test body; bounded by spec §3 M2.
- [ ] `test_roster.py::test_eligible_seats_partition` — test body; bounded by AC1 + AC2.
- [ ] `test_roster.py::test_eligible_seats_for_tier_plain_only` — test body; bounded by AC4.
- [ ] `test_engine_dispatch.py` two tests — obtain a planned complex task; bounded by "no assertion weakened".

---

## Acceptance Criteria

- [ ] `eligible_seats` for `standard` returns no strong seat and keeps roster order (spec AC1).
- [ ] `eligible_seats` for `complex` / `unknown` is unchanged (spec AC2).
- [ ] Empty `strong_models`: `standard` returns all seats (spec AC3).
- [ ] `eligible_seats_for_tier` returns only plain seats for the `standard` and `cheap` hints (spec AC4).
- [ ] `from parrot.flows.dev_loop.sdd_coder.roster import is_strong_seat` works.
- [ ] Both validation commands pass; `ruff check` is clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

---

## Test Specification

See the blueprint blocks for `test_roster.py`; the three `FILL IN` tests must each contain real assertions.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug strong-only-seats --feature-id FEAT-987`).
2. Verify the Codebase Contract before writing code (line numbers may have moved; the anchors are verbatim).
3. Implement from the blueprint; complete every FILL IN marker.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
5. Commit only the files this task lists.

---

## Completion Note


- Task: TASK-6211
- Feature: strong-only-seats
- Implementation SHA: e16aacd81f47af0f7a45aaad1b6dd8a14b9d1eb6
- Closed at (UTC): 2026-12-08T01:02:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 413.5s · Tokens: n/a |
