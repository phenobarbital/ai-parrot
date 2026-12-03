# TASK-5921: Tier/policy callbacks and builders (`on_event`, `interact`, `notify`, `build`)

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 (goals G1, G5). A tier — or its policy, as default — carries an async `on_event`
callback that must never reach Redis (the tier travels inside the persisted interaction). Authoring is
simplified with two tier factories (300 s default for interactive tiers, spec Q10) and a policy builder
that numbers tiers and derives a **stable** `policy_id` from the name, so every gunicorn worker registers
the same key (spec §2 "Multi-worker").

---

## Scope

**Ladder**: R7 · reuses `EscalationTier` (verified: `models.py:278`) and `EscalationPolicy` (verified: `models.py:325`) · est. 95 LOC

- Add `DEFAULT_INTERACT_TIMEOUT: float = 300.0` and export it in `__all__`.
- Add `on_event` to `EscalationTier` and `EscalationPolicy`: `Field(default=None, exclude=True, repr=False)`, async-only validator.
- Add `EscalationTier.interact(...)`, `EscalationTier.notify(...)`, `EscalationPolicy.build(...)`.
- Create `tests/human/test_policy_builders.py`.

**NOT in scope**: the manager registry that reads these callbacks (TASK-5924); changing the default of the
existing `EscalationTier.timeout` field — it stays 3600 s (spec Non-Goals, AC6); importing `events.py`,
`navconfig` or any channel module from `models.py` (spec §7).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | constant, two `on_event` fields + validators, three classmethods |
| `packages/ai-parrot/tests/human/test_policy_builders.py` | CREATE | M2 unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import re                                                     # verified: models.py:4 (already imported)
from typing import Any, Dict, List, Optional, Tuple            # verified: models.py:7 (extend with Awaitable, Callable)
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator   # verified: models.py:11
import inspect                                                # stdlib — add to the imports
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/models.py
__all__ = [ ... "EscalationTier", "EscalationPolicy", ... ]   # line 14; "EscalationPolicy", at line 25
class EscalationActionType(str, Enum):                        # line 270 — INTERACT = "interact", NOTIFY = "notify", TICKET = "ticket"
class EscalationTier(BaseModel):                              # line 278
    level: int = Field(ge=1)                                  # line 281
    name: str                                                 # line 282
    channel_type: Optional[str] = None                        # line 283
    target_humans: List[str] = Field(default_factory=list)    # line 290
    timeout: float = Field(default=3600.0, gt=0)              # line 291 — DO NOT change
    action_type: EscalationActionType = EscalationActionType.INTERACT   # line 292
    action_metadata: Dict[str, Any] = Field(default_factory=dict)       # line 293
    min_severity / business_hours                             # lines 296-310
    @model_validator(mode="after")
    def _check_interact_has_targets(self) -> "EscalationTier":  # line 313 — raises ValueError for INTERACT without targets
class EscalationPolicy(BaseModel):                            # line 325
    policy_id: str = Field(default_factory=lambda: str(uuid4()))   # line 328
    name: str                                                 # line 329
    tiers: List[EscalationTier] = Field(default_factory=list) # line 330
    @model_validator(mode="after")
    def _check_tier_levels(self) -> "EscalationPolicy":       # line 332 — levels must be contiguous 1..n
    def select_starting_tier(self, severity, now) -> Optional[EscalationTier]:   # line 344
class HumanInteraction(BaseModel):                            # line 380 — policy: Optional[EscalationPolicy] (line 404)
```
`NotifyBackend` reads `action_metadata` keys `provider`, `to`, `cc`, `cc_originator`, `subject_template`
(verified: `actions/backends/notify_provider.py:98,139-142,191`) — the `notify()` factory must produce those keys.

### Does NOT Exist
- ~~`EscalationTier.on_event`, `EscalationPolicy.on_event`~~ — created here
- ~~`EscalationTier.interact`, `EscalationTier.notify`, `EscalationPolicy.build`, `DEFAULT_INTERACT_TIMEOUT`~~ — created here
- ~~an import of `parrot.human.events` in `models.py`~~ — forbidden (type the callback as `Callable[[Any], Awaitable[None]]`)
- ~~`parrot.bots.flows.flow.node_configs.EscalationPolicyDef` relation~~ — that `EscalationPolicy` is a different class (flows); untouched

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_policy_builders.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/models.py#EscalationTier",
    "sym:packages/ai-parrot/src/parrot/human/models.py#EscalationPolicy",
    "sym:packages/ai-parrot/src/parrot/human/models.py#EscalationActionType",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanInteraction"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `models.py` has `from __future__ import annotations`: pydantic resolves `Callable` / `Awaitable` from the module
  globals, so they MUST be imported from `typing` (otherwise the model fails to build).
- `exclude=True` keeps `on_event` out of `model_dump()` / `model_dump_json()`, including when the policy is nested in
  `HumanInteraction.policy` (AC5). A tier loaded from Redis has `on_event=None` — the manager's registry resolves it.
- `build()` renumbers with `model_copy(update={"level": i})` so the callable survives (a dump/re-validate would drop it).
- `policy_id` = `re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")` — strip the edge dashes so a symbol-only name
  yields an empty id, which is what makes the spec's "id is empty ⇒ ValueError" rule reachable;
  `"expense-tiered-approval"` maps to itself.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import inspect` and extend the typing import with `Awaitable, Callable` — *why*: validator + field types.
2. Add `DEFAULT_INTERACT_TIMEOUT` and `_ensure_async_callback` above `class EscalationTier` — *why*: one rule shared by both validators.
3. Add the `on_event` field, validator and two factories to `EscalationTier` — *why*: spec §3 Module 2 skeleton.
4. Add the `on_event` field, validator and `build()` to `EscalationPolicy` — *why*: same.
5. Add `"DEFAULT_INTERACT_TIMEOUT"` to `__all__` — *why*: public constant of the skeleton.
6. Write the tests — *why*: spec §4 M2 rows, AC4–AC7, AC13 (import-light).

### `packages/ai-parrot/src/parrot/human/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^from typing import Any, Dict, List, Optional, Tuple$' models.py)
# REPLACE line 7 with:
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
# and add `import inspect` next to `import re` (line 4).

# occurrences: 1 (verified: grep -c '    "EscalationPolicy",' models.py) — line 25
# AFTER — insert below `    "EscalationPolicy",`:
    "DEFAULT_INTERACT_TIMEOUT",

# BEFORE — insert above `class EscalationTier(BaseModel):` (verified: models.py:278, occurrences: 1)
DEFAULT_INTERACT_TIMEOUT: float = 300.0
"""Seconds an interactive tier built by ``EscalationTier.interact`` waits before escalating."""


def _ensure_async_callback(value: Any) -> Any:
    """Return ``value`` when it is ``None`` or an ``async def`` callable; raise ``ValueError`` otherwise."""
    if value is None or inspect.iscoroutinefunction(value):
        return value
    raise ValueError("on_event must be an async callable (async def); sync callables are not supported")

# INSIDE class EscalationTier — add after the `business_hours` field, before `_check_interact_has_targets`:
    on_event: Optional[Callable[[Any], Awaitable[None]]] = Field(default=None, exclude=True, repr=False)
    """Async callback for this tier's transitions. Never serialized; a tier loaded
    from Redis has ``on_event=None`` — the manager resolves callbacks from its registry."""

    @field_validator("on_event")
    @classmethod
    def _check_on_event_is_async(cls, v: Any) -> Any:
        """Raise ``ValueError`` unless ``v`` is ``None`` or ``inspect.iscoroutinefunction(v)``."""
        return _ensure_async_callback(v)

# INSIDE class EscalationTier — add after `_check_interact_has_targets`:
    @classmethod
    def interact(cls, name: str, targets: List[str], *, channel: str = "teams",
                 timeout: float = DEFAULT_INTERACT_TIMEOUT,
                 on_event: Optional[Callable[[Any], Awaitable[None]]] = None) -> "EscalationTier":
        """Interactive tier (``action_type=INTERACT``) with ``level=1`` as a placeholder
        that ``EscalationPolicy.build`` renumbers. Raises ``ValueError`` when ``targets`` is empty
        (existing ``_check_interact_has_targets``)."""
        return cls(level=1, name=name, channel_type=channel, target_humans=list(targets),
                   timeout=timeout, action_type=EscalationActionType.INTERACT, on_event=on_event)

    @classmethod
    def notify(cls, name: str, to: List[str], *, provider: str = "email",
               cc_originator: bool = False, subject_template: Optional[str] = None,
               on_event: Optional[Callable[[Any], Awaitable[None]]] = None) -> "EscalationTier":
        """One-way tier (``action_type=NOTIFY``) whose ``action_metadata`` is
        ``{"kind": "notify", "provider": provider, "to": to, "cc_originator": cc_originator}``
        plus ``subject_template`` when given. ``level=1`` placeholder; ``timeout`` keeps the field default."""
        metadata: Dict[str, Any] = {"kind": "notify", "provider": provider, "to": list(to),
                                    "cc_originator": cc_originator}
        if subject_template is not None:
            metadata["subject_template"] = subject_template
        return cls(level=1, name=name, action_type=EscalationActionType.NOTIFY,
                   action_metadata=metadata, on_event=on_event)

# INSIDE class EscalationPolicy — add after `tiers`, plus the validator and build() after `_check_tier_levels`:
    on_event: Optional[Callable[[Any], Awaitable[None]]] = Field(default=None, exclude=True, repr=False)
    """Default async callback for tiers that declare none. Same validator rule as the tier."""

    @field_validator("on_event")
    @classmethod
    def _check_on_event_is_async(cls, v: Any) -> Any:
        """Raise ``ValueError`` unless ``v`` is ``None`` or an ``async def`` callable."""
        return _ensure_async_callback(v)

    @classmethod
    def build(cls, name: str, tiers: List[EscalationTier], *,
              on_event: Optional[Callable[[Any], Awaitable[None]]] = None) -> "EscalationPolicy":
        """Return a policy whose tiers are renumbered 1..n in list order (callbacks preserved)
        and whose ``policy_id`` is ``name`` lower-cased with every run of non-alphanumerics
        replaced by ``-``. Raises ``ValueError`` when ``tiers`` is empty or the id is empty."""
        if not tiers:
            raise ValueError("EscalationPolicy.build requires at least one tier")
        policy_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if not policy_id:
            raise ValueError(f"Cannot derive a policy_id from name {name!r}")
        renumbered = [tier.model_copy(update={"level": index}) for index, tier in enumerate(tiers, start=1)]
        return cls(policy_id=policy_id, name=name, tiers=renumbered, on_event=on_event)
```
**Why this shape**: signatures, defaults and metadata keys are the spec §3 Module 2 skeleton verbatim. The field
`timeout` default (3600) is untouched — only the factory defaults to 300 (AC6). `model_copy` keeps the callable
because it copies the instance dict instead of serializing.

### `packages/ai-parrot/tests/human/test_policy_builders.py` (CREATE)
```python
"""FEAT-940 Module 2: tier/policy callbacks, factories and the stable policy builder."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import parrot.human.models as models_mod
from parrot.human.models import (
    DEFAULT_INTERACT_TIMEOUT,
    EscalationActionType,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
)


async def _cb(event) -> None:
    return None


def _sync_cb(event) -> None:
    return None


def test_on_event_rejects_sync_callable() -> None:
    """AC4: a sync callable on a tier or a policy raises ValueError."""
    # FILL IN: pytest.raises(ValueError) for EscalationTier.interact("t", ["a@x.com"], on_event=_sync_cb)
    #   and for EscalationPolicy(name="p", on_event=_sync_cb); the async _cb is accepted on both


def test_on_event_not_serialized() -> None:
    """AC5: on_event is absent from model_dump()/model_dump_json() of tier, policy and interaction."""
    # FILL IN: build tier+policy with _cb, embed the policy in HumanInteraction(question="q", policy=...),
    #   assert "on_event" not in each model_dump() (nested too) and not in model_dump_json();
    #   HumanInteraction.model_validate_json(dump).policy.tiers[0].on_event is None


def test_interact_factory_defaults() -> None:
    """AC6: interact() defaults to 300 s; the field default stays 3600."""
    tier = EscalationTier.interact("T1", ["a@x.com"])
    assert tier.timeout == DEFAULT_INTERACT_TIMEOUT == 300.0
    assert EscalationTier.model_fields["timeout"].default == 3600.0
    # FILL IN: action_type == INTERACT, channel_type == "teams", level == 1; empty targets raise ValueError


def test_notify_factory_metadata() -> None:
    """notify() produces the NotifyBackend metadata keys and action_type NOTIFY."""
    # FILL IN: with and without subject_template; keys kind/provider/to/cc_originator; timeout == 3600.0


def test_build_renumbers_and_stable_id() -> None:
    """AC7: levels 1..n in list order, callbacks preserved, policy_id stable across builds."""
    # FILL IN: build("Expense Tiered Approval", [interact, interact(on_event=_cb), notify]) twice;
    #   levels == [1, 2, 3]; tiers[1].on_event is _cb; both ids equal "expense-tiered-approval";
    #   build("x", []) and build("!!!", [tier]) raise ValueError


def test_models_module_stays_import_light() -> None:
    """Spec §7 / AC13: models.py imports neither navconfig, parrot.human.events nor a channel module."""
    tree = ast.parse(Path(models_mod.__file__).read_text())
    # FILL IN: collect every Import/ImportFrom module name; assert none starts with "navconfig",
    #   none is ".events"/"parrot.human.events", none contains "channels"
```

### FILL IN checklist
- [ ] the five test bodies — bounded by spec §4 M2 rows and AC4–AC7
- [ ] `test_models_module_stays_import_light` — static AST check; bounded by spec §7 "models.py must not import ..."

---

## Acceptance Criteria

- [ ] AC4: a sync `on_event` on a tier or a policy raises `ValueError` at construction
- [ ] AC5: `on_event` never appears in dumps of tier, policy or interaction
- [ ] AC6: `EscalationTier.interact(...)` defaults to 300 s; `EscalationTier.timeout` field default is still 3600
- [ ] AC7: `EscalationPolicy.build(name, tiers)` numbers tiers 1..n and the `policy_id` is deterministic
- [ ] Existing `EscalationTier(...)` / `EscalationPolicy(...)` calls behave as before (AC28): `tests/test_human_models.py` passes
- [ ] `ruff check` clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_policy_builders.py -q`
- `pytest packages/ai-parrot/tests/test_human_models.py -q`

---

## Test Specification

See the CREATE block above (six tests).

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 2, §5 AC4–AC7, AC28) and check `Depends-on` in the per-spec index.
3. Verify the Codebase Contract before writing code; fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5921 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task with no corrections.
Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 290s · Tokens: n/a
Review: coder-review:841026a2303f86c9c21002d8

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 128 passed,
0 failed, 1 skipped; the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.


Feature code review correction: JSON schema generation with callable fields (test_models_with_callbacks_still_generate_json_schema) — fix 3bc29635fe. Feedback: coder-feedback:99124ffc4ea958e0f7639116
