# TASK-6057: Cost provenance schema on AttemptTelemetry and SeatUsageSummary

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1 (G4, AC-9). Every Antigravity attempt must carry a nullable cost plus *where it came from*
(`cost_source`) and *what it covers* (`cost_coverage`). Today `AttemptTelemetry` has no cost at all and
`SeatUsageSummary.cost_usd` has no provenance. This task adds the fields only; moving them through the engine is
TASK-6058.

---

## Scope

**Ladder**: R6 · reuses `AttemptTelemetry` (`models/telemetry.py:43`), `SeatUsageSummary` (`session_state.py:426`) · est. 20 LOC

- Add the `CostSource` and `CostCoverage` `Literal` aliases to `models/telemetry.py`.
- Add `total_cost_usd`, `cost_source`, `cost_coverage` to `AttemptTelemetry`, all defaulted so legacy payloads validate.
- Add `cost_source` and `cost_coverage` to `SeatUsageSummary` (plain `str`, defaults `"unavailable"` / `"unknown"`).
- Create `sdd_coder/test_antigravity_telemetry.py` with the M1 test.

**NOT in scope**: copying the fields in `AttemptTelemetryCollector.record()`, `AttemptUsageRow`, seat aggregation,
`measurement_projection` (all TASK-6058). Any dispatcher change.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/telemetry.py` | MODIFY | Literal aliases + 3 fields on `AttemptTelemetry` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py` | MODIFY | 2 fields on `SeatUsageSummary` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py` | CREATE | M1 unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry, TurnUsage  # models/telemetry.py:27,43
from parrot.flows.dev_loop.session_state import SeatUsageSummary              # session_state.py:426
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/models/telemetry.py
from typing import Any, Dict, List, Literal, Optional        # line 12 — Literal already imported
from pydantic import BaseModel, Field                         # line 14
class AttemptTelemetry(BaseModel):                            # line 43
    resolved_model: str = Field("", max_length=200)
    turns: int = Field(0, ge=0)
    terminal: Literal["completed", "failed", "salvaged"] = "completed"
    error_class: str = Field("", max_length=120)
    provider_input_tokens: Optional[int] = Field(None, ge=0)
    provider_output_tokens: Optional[int] = Field(None, ge=0)
    turn_series: List[TurnUsage] = Field(default_factory=list, max_length=MAX_TURN_SERIES)
    turns_with_unknown_usage: int = Field(0, ge=0)
    budget_report: Optional[Dict[str, Any]] = None            # last field

# packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py
class SeatUsageSummary(_Frozen):                              # line 426
    ...
    cost_usd: Optional[float] = None
    usage_known: bool = Field(default=False, description="At least one attempt reported provider token usage.")  # last field
```

### Does NOT Exist
- ~~`AttemptTelemetry.total_cost_usd`~~ — not yet (only `DispatchCompleted.total_cost_usd`, `session_state.py:656`)
- ~~`cost_source` / `cost_coverage`~~ anywhere under `packages/ai-parrot/src` — not yet
- ~~`parrot.flows.dev_loop.models.telemetry.CostSource`~~ — added by this task

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/models/telemetry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/models/telemetry.py#AttemptTelemetry",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py#SeatUsageSummary"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Every new field has a default: journals and payloads written before this feature must still validate (AC-9).
- Unknown cost is `None`, never `0.0` — a `0` reads as "free" (spec §7 Cost aggregation rules).
- `SeatUsageSummary` keeps `str` for the two fields (spec skeleton): it is a frozen projection model and
  `"mixed"`/`"partial"` are produced by aggregation, not validated input.

---

## Implementation Blueprint

### Steps (in order)
1. Add the two aliases above `class AttemptTelemetry` — *why*: TASK-6058, TASK-6059 and TASK-6066 import them by name.
2. Append the three fields after `budget_report` — *why*: appending keeps the existing field order of serialized payloads.
3. Append the two fields after `usage_known` in `SeatUsageSummary`.
4. Write the test file.

### `packages/ai-parrot/src/parrot/flows/dev_loop/models/telemetry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class AttemptTelemetry(BaseModel):' models/telemetry.py)
# BEFORE — insert above `class AttemptTelemetry(BaseModel):` (verified: models/telemetry.py:43)
CostSource = Literal["provider", "pricing_table_estimate", "quota/unavailable", "unavailable", "mixed"]
"""Where an attempt's cost came from. ``mixed`` only appears in seat aggregates (FEAT-966)."""

CostCoverage = Literal["model_tokens_only", "total_reported", "partial", "unknown"]
"""What an attempt's cost covers. ``total_reported`` only where the provider documents that scope (FEAT-966)."""


# AFTER — append below the `budget_report` field and its docstring, inside AttemptTelemetry
    total_cost_usd: Optional[float] = Field(None, ge=0)
    """Terminal cost of this attempt; ``None`` when unknown — never ``0.0`` for unknown (FEAT-966)."""
    cost_source: CostSource = "unavailable"
    cost_coverage: CostCoverage = "unknown"
```
**Why this shape**: names, types and defaults are fixed by spec §2 Data Models. Do not add validators that relate
`cost_source` to `total_cost_usd` — `quota/unavailable` with a `None` cost is a valid, meaningful state.

### `packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class SeatUsageSummary(_Frozen):' session_state.py)
# AFTER — append below the `usage_known: bool = Field(...)` line of SeatUsageSummary (verified: session_state.py:450)
    cost_source: str = Field(default="unavailable", description="Shared source of the known costs, or 'mixed' (FEAT-966).")
    cost_coverage: str = Field(default="unknown", description="Coverage of cost_usd; 'partial' when not every attempt is known.")
```
**Why**: the summary is the MCP/report-facing roll-up; provenance must travel with `cost_usd` (AC-10).

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py` (CREATE)
```python
"""FEAT-966 cost provenance: schema (M1) and transport (M2, extended by TASK-6058)."""

from __future__ import annotations

from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry
from parrot.flows.dev_loop.session_state import SeatUsageSummary


def test_attempt_telemetry_cost_defaults() -> None:
    """A legacy payload without cost keys validates to None / unavailable / unknown."""
    telemetry = AttemptTelemetry.model_validate({"resolved_model": "m", "turns": 2})
    # FILL IN: assert total_cost_usd is None, cost_source == "unavailable", cost_coverage == "unknown"


def test_attempt_telemetry_rejects_negative_cost() -> None:
    # FILL IN: pydantic.ValidationError for total_cost_usd=-1 — bounded by Field(ge=0)
    ...


def test_seat_usage_summary_cost_defaults() -> None:
    summary = SeatUsageSummary(seat="s")
    # FILL IN: cost_usd is None, cost_source == "unavailable", cost_coverage == "unknown"
```

### FILL IN checklist
- [ ] `test_antigravity_telemetry.py` — three test bodies; bounded by AC-9 (legacy payloads load)

---

## Acceptance Criteria

- [ ] `AttemptTelemetry` and `SeatUsageSummary` carry the fields with the defaults above
- [ ] A payload without the new keys validates (AC-9, backward compatibility)
- [ ] Existing telemetry tests still pass
- [ ] `ruff check` clean on the changed files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_attempt_telemetry_models.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_summary.py -q`

---

## Test Specification

See the CREATE block above: `test_attempt_telemetry_cost_defaults`, `test_attempt_telemetry_rejects_negative_cost`,
`test_seat_usage_summary_cost_defaults`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Read the spec; confirm every `Depends-on` task is `done` in `sdd/tasks/index/antigravity-agent-sdd-coder.json`.
3. Verify the Codebase Contract before writing code; fix the contract first if anything moved.
4. Implement from the blueprint, complete every `# FILL IN:`, never change a fixed signature or path.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
6. Close with `parrot sdd task close TASK-6057 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6057
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: e40a9cbb564af7626e041bbc20f8b6b589fbb3ff
- Closed at (UTC): 2026-12-04T20:49:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 271.6s · Tokens: n/a |
