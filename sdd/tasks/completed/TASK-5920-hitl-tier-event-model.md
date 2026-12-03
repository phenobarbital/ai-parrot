# TASK-5920: Tier event model (`HitlTierEvent`, `TierCallback`)

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. Every tier/policy callback receives exactly one typed payload: `HitlTierEvent`.
The manager (TASK-5924 onward) builds it from its existing emissions and hands it to the callback;
the two new emissions (`hitl.tier.decided`, `hitl.interaction.cancelled`) use it directly as their
`on_event` payload. This task only adds the model, its `kind` literal and the callback type alias.

---

## Scope

**Ladder**: R7 · reuses the pattern of the five `Hitl*Event` models (verified: `events.py:37`) · est. 45 LOC

- Add `TierEventKind`, `HitlTierEvent` and `TierCallback` to `parrot/human/events.py`, before `__all__`.
- Add the three names to `__all__`.
- Mention the two new event names in the module docstring list.
- Create `tests/human/test_tier_callbacks.py` with `test_tier_event_defaults`.

**NOT in scope**: emitting anything (TASK-5924, 5925, 5927); fields on `EscalationTier`/`EscalationPolicy`
(TASK-5921); lazy exports in `parrot/human/__init__.py` (TASK-5930).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `TierEventKind`, `HitlTierEvent`, `TierCallback`, `__all__` |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | CREATE | `test_tier_event_defaults` (later tasks append to this file) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, Dict, Literal, Optional   # verified: events.py:28 (extend with Awaitable, Callable)
from pydantic import BaseModel, Field             # verified: events.py:30
from datetime import datetime, timezone           # verified: events.py:27
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/events.py
def _utcnow() -> datetime:                         # line 33 — reuse as the timestamp default factory
class HitlTierEnteredEvent(BaseModel):             # line 37 — pattern: event_name Literal + fields + timestamp
class HitlChainExhaustedEvent(BaseModel):          # last model before __all__
__all__ = [                                        # line 140 — 5 entries today
```

### Does NOT Exist
- ~~`parrot.human.events.HitlTierEvent` / `TierCallback` / `TierEventKind`~~ — created by this task
- ~~`HitlDecisionEvent`, `HitlCancelledEvent`~~ — do NOT create per-kind models; the spec uses one `HitlTierEvent` with `kind`
- ~~an `event_name` field on `HitlTierEvent`~~ — the skeleton has none; do not add one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/events.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tier_callbacks.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/events.py#_utcnow",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierEnteredEvent"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Field names, defaults and the ten `kind` literals are fixed by spec §3 Module 1 — copy them exactly.
- `TierCallback` is `Callable[[HitlTierEvent], Awaitable[None]]` (async only — spec Q12).
- Keep `events.py` dependency-free beyond pydantic/stdlib (it is imported by `manager.py`).

---

## Implementation Blueprint

### Steps (in order)
1. Extend the typing import with `Awaitable, Callable` — *why*: `TierCallback` needs both.
2. Insert the blueprint block immediately before `__all__ = [` — *why*: keeps every model above the export list, like the existing five.
3. Append the three names to `__all__` — *why*: spec §3 Module 1 requires them exported.
4. Add the two new event names to the docstring list — *why*: the docstring is the catalogue of emission names readers use.
5. Create the test file — *why*: AC27 / spec §4 `test_tier_event_defaults`.

### `packages/ai-parrot/src/parrot/human/events.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^from typing import Any, Dict, Literal, Optional$' events.py)
# REPLACE line 28 with:
from typing import Any, Awaitable, Callable, Dict, Literal, Optional

# occurrences: 1 (verified: grep -c '^- ``"hitl.chain.exhausted"``' events.py — line 21)
# AFTER — insert below that docstring line:
# - ``"hitl.tier.decided"`` — ``HitlTierEvent`` (``kind`` ``approved`` / ``rejected``)
# - ``"hitl.interaction.cancelled"`` — ``HitlTierEvent`` (``kind`` ``cancelled``)
# (write them as docstring lines with the same "- ``...`` — ``...``" format, no leading "#")

# occurrences: 1 (verified: grep -c '^__all__ = \[' events.py)
# BEFORE — insert above `__all__ = [` (verified: events.py:140)
TierEventKind = Literal[
    "entered", "approved", "rejected", "escalated", "timeout", "advanced",
    "action_executed", "action_failed", "exhausted", "cancelled",
]


class HitlTierEvent(BaseModel):
    """One tier transition, as delivered to a tier/policy ``on_event`` callback.

    ``tier_level`` is the level the transition happened on (0 when no tier applies).
    ``respondent`` and ``value`` are set for ``approved`` / ``rejected`` only.
    ``cause`` carries the manager's cause string for ``entered`` / ``advanced`` /
    ``escalated`` / ``timeout``; ``action_metadata`` is set for ``action_executed``
    and carries ``{"reason": ...}`` for ``action_failed`` and ``cancelled``.
    """

    kind: TierEventKind
    interaction_id: str
    policy_id: Optional[str] = None
    tier_level: int = 0
    tier_name: Optional[str] = None
    cause: Optional[str] = None
    respondent: Optional[str] = None
    value: Any = None
    originator: Optional[str] = None
    source_agent: Optional[str] = None
    question: Optional[str] = None
    action_metadata: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=_utcnow)


TierCallback = Callable[[HitlTierEvent], Awaitable[None]]
"""Async callable attached to a tier or policy; receives one :class:`HitlTierEvent`."""

# and inside __all__, after "HitlChainExhaustedEvent",:
#     "HitlTierEvent",
#     "TierCallback",
#     "TierEventKind",
```
**Why this shape**: verbatim from spec §3 Module 1; `timestamp` reuses `_utcnow` so all HITL events share one clock.
Nothing else in `events.py` changes — the five existing models keep their names and payloads (AC10).

### `packages/ai-parrot/tests/human/test_tier_callbacks.py` (CREATE)
```python
"""Tests for FEAT-940 tier lifecycle callbacks (HitlTierEvent, manager dispatch, decisions).

Later FEAT-940 tasks append their tests to this module.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot.human.events import HitlTierEvent


def test_tier_event_defaults() -> None:
    """Only kind + interaction_id are required; an unknown kind is rejected."""
    event = HitlTierEvent(kind="approved", interaction_id="i-1")
    # FILL IN: assert the defaults — tier_level == 0, policy_id/tier_name/cause/respondent/value/
    #   originator/source_agent/question are None, action_metadata == {}, timestamp is tz-aware
    #   — bounded by spec §3 Module 1 field list
    with pytest.raises(ValidationError):
        HitlTierEvent(kind="decided", interaction_id="i-1")
```

### FILL IN checklist
- [ ] `test_tier_callbacks.py::test_tier_event_defaults` — assert every default; bounded by spec §3 Module 1

---

## Acceptance Criteria

- [ ] `from parrot.human.events import HitlTierEvent, TierCallback, TierEventKind` works
- [ ] `HitlTierEvent(kind=..., interaction_id=...)` builds with defaults; an unknown `kind` raises `ValidationError` (AC1 groundwork)
- [ ] The five existing event models are unchanged (AC10)
- [ ] `ruff check packages/ai-parrot/src/parrot/human/events.py packages/ai-parrot/tests/human/test_tier_callbacks.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`

---

## Test Specification

See the CREATE block above: `test_tier_event_defaults`.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 1, §4, §5) and check `Depends-on` in `sdd/tasks/index/hitl-interaction-actions-callbacks.json`.
3. Verify the Codebase Contract before writing code; fix a stale entry in this file first.
4. Mark the task `in-progress` in the per-spec index, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` (the shared venv imports the main checkout otherwise).
6. Commit only the files listed above; close with `parrot sdd task close TASK-5920 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task with no corrections.
Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 182s · Tokens: n/a
Review: coder-review:648e51697a1bb5424653764d

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 128 passed,
0 failed, 1 skipped; the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
