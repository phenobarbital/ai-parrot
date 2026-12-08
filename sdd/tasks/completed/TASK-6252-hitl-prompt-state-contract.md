# TASK-6252: Channel contract and prompt states

**Feature**: FEAT-993 — Update Sent HITL Adaptive Cards in Teams
**Spec**: `sdd/specs/hitl-update-adaptive-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implement spec §3 Module 1 for FEAT-993. The optional method preserves existing channel implementations, while lazy export wiring avoids importing optional Teams/Telegram dependencies.

---

## Scope

**Ladder**: R7 · reuses No-op optional hook pattern `HumanChannel.register_cancel_handler` — verified: `packages/ai-parrot/src/parrot/human/channels/base.py:181`; `InteractionStatus` has no approve/reject/recorded value — verified: `packages/ai-parrot/src/parrot/human/models.py:74`. Does NOT Exist `PromptState`, `HumanChannel.update_interaction` (query: `grep -rnE 'update_interaction\|PromptState' packages/*/src --include=*.py`) · serves G5, G7, AC 9 · new code 1 enum, 1 method, 1 alias change · est. ~40 LOC

The package __init__.py change is explicitly required by M1's re-export instruction; preserve all three export sites. Test only the new channel contract here; manager behavior belongs to M2.

### Binding module requirements (spec §3)

- **Path**: `packages/ai-parrot/src/parrot/human/models.py`, `packages/ai-parrot/src/parrot/human/channels/base.py`
- **Responsibility**: the `PromptState` value type, the optional update hook, and the widened callback type.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/models.py  (modifies; add after InteractionStatus)
  class PromptState(str, Enum):  # InteractionStatus verified: models.py:74
      """What a prompt already sent to a human should now show.

      APPROVED / REJECTED / COMPLETED / EXPIRED / CANCELLED are terminal; RECORDED and ESCALATED may
      later be replaced by a terminal state.
      """
      APPROVED = "approved"
      REJECTED = "rejected"
      COMPLETED = "completed"
      RECORDED = "recorded"
      ESCALATED = "escalated"
      EXPIRED = "expired"
      CANCELLED = "cancelled"

      @property
      def is_terminal(self) -> bool:
          """True for every state except RECORDED and ESCALATED."""

  # packages/ai-parrot/src/parrot/human/channels/base.py  (modifies)
  ResponseCallback = Callable[["HumanResponse"], Awaitable[Optional["PromptState"]]]  # verified: base.py:44

  class HumanChannel(ABC):  # verified: base.py:47
      async def update_interaction(
          self,
          interaction_id: str,
          recipient: str,
          *,
          delivery_id: Optional[str],
          state: "PromptState",
          respondent: Optional[str] = None,
          decided_at: Optional[datetime] = None,
      ) -> bool:
          """Change a prompt already sent to ``recipient`` so it shows ``state`` and accepts no answer.

          Non-abstract; the default does nothing and returns False. Implementations are best-effort:
          they swallow transport errors and return False, and are idempotent.

          Args:
              interaction_id: Interaction the prompt belongs to.
              recipient: Address the prompt was dispatched to.
              delivery_id: The delivery attempt that produced the prompt, when known.
              state: What the prompt must now show.
              respondent: Display name (or id) of who decided, for APPROVED / REJECTED / COMPLETED.
              decided_at: When the state was reached (UTC).

          Returns:
              True when a sent prompt was found and updated.
          """
  ```
  Also update the `register_response_handler` docstring (it says the callback "returns `None`") and
  re-export `PromptState` wherever `InteractionStatus` is exported from `parrot.human`.

**NOT in scope**: other modules' production changes, new dependencies, retry infrastructure, event-bus redesign, Action.Execute, locale frameworks or changes to server-side authorization/consensus.

**Parallelism**: Independent channel contract; owns models, base channel, lazy package exports and its new contract tests. No shared external resource.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | Module 1 deliverable |
| `packages/ai-parrot/src/parrot/human/channels/base.py` | MODIFY | Module 1 deliverable |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | Module 1 deliverable |
| `packages/ai-parrot/tests/human/test_prompt_updates.py` | CREATE | Focused regression coverage |

---

## Codebase Contract (Anti-Hallucination)

Verified against `ca6be54e2284836cc9039aa370f5a6cc9a4790a4` on dev. Dependency-created symbols are explicitly marked below; recheck after dependencies land.

### Verified Imports

```python
from enum import Enum
from datetime import datetime
from typing import Optional, Callable, Awaitable
import pytest
from parrot.human.channels.base import HumanChannel, ResponseCallback
from parrot.human.models import HumanInteraction
from parrot.human.models import PromptState  # created by this task
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml; Pydantic in core; Bot Framework is provided by the existing integrations msteams dependencies. Repository import evidence is in the signatures below and the existing import blocks of each target.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/models.py:74
class InteractionStatus(str, Enum):
# packages/ai-parrot/src/parrot/human/models.py:521
class HumanInteraction(BaseModel):
```

```python
# packages/ai-parrot/src/parrot/human/channels/base.py:47
class HumanChannel(ABC):
# packages/ai-parrot/src/parrot/human/channels/base.py:181
async def register_cancel_handler(self, callback: CancelCallback) -> None:
# packages/ai-parrot/src/parrot/human/channels/base.py:170
async def register_response_handler(self, callback: ResponseCallback) -> None:
```

```python
# packages/ai-parrot/src/parrot/human/__init__.py:63
def __getattr__(name: str):
```

### Does NOT Exist

- PromptState and HumanChannel.update_interaction are absent before this task.
- InteractionStatus has no APPROVED, REJECTED or RESOLVED values.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/human/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/human/channels/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/human/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_prompt_updates.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionStatus",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanInteraction",
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel",
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel.register_cancel_handler",
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel.register_response_handler",
    "sym:packages/ai-parrot/src/parrot/human/__init__.py#__getattr__"
  ]
}
```

---

## Implementation Notes

Keep changes limited to declared files. Use typed functions and Google-style docstrings; preserve existing import conventions. Use the shared activated venv and prefix worktree tests with PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src. Do not uv sync in a worktree. Store validation output under artifacts/logs/FEAT-993/. No source implementation is part of this planning run.

No Delegation Contract is signed: the blueprints retain bounded test/behavior or documentation decisions and therefore use the normal implementation route.

---

## Implementation Blueprint

These are scoped edit fragments, not replacement files unless marked CREATE. Complete every FILL IN before finalizing implementation.

### Steps (in order)

1. Recheck the listed anchors and dependency contracts — source freshness protects against unrelated changes.
2. Apply the mechanical signatures, imports and wiring below — the spec fixes their public contract.
3. Complete the bounded behaviors and test cases from Scope — tests must exercise the stated outcomes.
4. Run this task's Validation Commands and changed-file lint — verify the contract without widening scope.

### `packages/ai-parrot/src/parrot/human/models.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``class InteractionStatus(str, Enum):``; occurrences: 1; `packages/ai-parrot/src/parrot/human/models.py:74`.

```python
# Anchor: 'class InteractionStatus(str, Enum):'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/models.py:74
# AFTER the complete InteractionStatus class; retain its existing values.
class PromptState(str, Enum):
    """Display state of a sent prompt; recorded and escalated are non-terminal."""

    APPROVED = "approved"
    REJECTED = "rejected"
    COMPLETED = "completed"
    RECORDED = "recorded"
    ESCALATED = "escalated"
    EXPIRED = "expired"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        """Return whether this state ends the prompt lifecycle."""
        return self not in (PromptState.RECORDED, PromptState.ESCALATED)

# Add "PromptState" beside "InteractionStatus" in the existing __all__.
```

**Why**: The optional method preserves existing channel implementations, while lazy export wiring avoids importing optional Teams/Telegram dependencies.

### `packages/ai-parrot/src/parrot/human/channels/base.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``ResponseCallback = Callable[["HumanResponse"], Awaitable[None]]``; occurrences: 1; `packages/ai-parrot/src/parrot/human/channels/base.py:44`.
- Anchor: ``    async def register_cancel_handler(``; occurrences: 1; `packages/ai-parrot/src/parrot/human/channels/base.py:181`.

```python
# Anchor: 'ResponseCallback = Callable[["HumanResponse"], Awaitable[None]]'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/channels/base.py:44
# Anchor: '    async def register_cancel_handler('; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/channels/base.py:181
# Add datetime to imports, and PromptState to the TYPE_CHECKING model imports.
from datetime import datetime

ResponseCallback = Callable[["HumanResponse"], Awaitable[Optional["PromptState"]]]

# INSIDE HumanChannel, before register_cancel_handler (no abstractmethod).
async def update_interaction(
    self, interaction_id: str, recipient: str, *, delivery_id: Optional[str],
    state: "PromptState", respondent: Optional[str] = None,
    decided_at: Optional[datetime] = None,
) -> bool:
    """Change a sent prompt without requiring existing channels to implement updates.

    Args:
        interaction_id: Interaction owning the prompt.
        recipient: Address used for delivery.
        delivery_id: Original delivery attempt, when known.
        state: Display state with no available answer actions.
        respondent: Decider display name or identity, when applicable.
        decided_at: Time of the state change in UTC.

    Returns:
        False by default. Implementations return True only for a successful update.
    """
    return False

# Change register_response_handler's docstring: callback returns a prompt state
# for an accepted answer, or None when ignored; no callback registration change.
```

**Why**: The optional method preserves existing channel implementations, while lazy export wiring avoids importing optional Teams/Telegram dependencies.

### `packages/ai-parrot/src/parrot/human/__init__.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``    "InteractionStatus": ".models",``; occurrences: 1; `packages/ai-parrot/src/parrot/human/__init__.py:27`.
- Anchor: ``        InteractionStatus,``; occurrences: 1; `packages/ai-parrot/src/parrot/human/__init__.py:83`.
- Anchor: ``    "InteractionStatus",``; occurrences: 1; `packages/ai-parrot/src/parrot/human/__init__.py:132`.

```python
# Anchor: '    "InteractionStatus": ".models",'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/__init__.py:27
# Anchor: '        InteractionStatus,'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/__init__.py:83
# Anchor: '    "InteractionStatus",'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/__init__.py:132
# In _LAZY_EXPORTS, immediately after "InteractionStatus": ".models", add:
"PromptState": ".models",
# In the TYPE_CHECKING .models import, immediately after InteractionStatus, add:
PromptState,
# In __all__, immediately after "InteractionStatus", add:
"PromptState",
# Retain PEP 562 lazy resolution: do not eagerly import the models at runtime.
```

**Why**: The optional method preserves existing channel implementations, while lazy export wiring avoids importing optional Teams/Telegram dependencies.

### `packages/ai-parrot/tests/human/test_prompt_updates.py` (CREATE)

CREATE: the following is the whole-file starting point; fill test bodies before running validation.

```python
"""Contract coverage for optional HITL prompt updates."""
from typing import Optional

import pytest

from parrot.human.channels.base import HumanChannel, ResponseCallback
from parrot.human.models import HumanInteraction, PromptState


class MinimalChannel(HumanChannel):
    """Implement only the pre-existing abstract channel interface."""

    async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
        return True

    async def send_notification(self, recipient: str, message: str) -> Optional[bool]:
        return True

    async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:
        return False

    async def register_response_handler(self, callback: ResponseCallback) -> None:
        self.callback = callback


@pytest.mark.parametrize("state", list(PromptState))
def test_prompt_state_is_terminal(state: PromptState) -> None:
    """Only recorded and escalated may later become terminal."""
    # FILL IN: assert all seven values and package re-export; bounded by M1/AC9.


@pytest.mark.asyncio
async def test_update_interaction_default_is_noop() -> None:
    """Old channel implementations inherit a harmless update method."""
    # FILL IN: instantiate MinimalChannel and await the default hook for every state.
    # Assert False and verify no new abstract requirement; bounded by M1/AC9.
```

**Why**: The optional method preserves existing channel implementations, while lazy export wiring avoids importing optional Teams/Telegram dependencies. Reuse the fixtures and helpers listed in the contract; assert outcomes rather than copying the implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/models.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot/src/parrot/human/channels/base.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot/src/parrot/human/__init__.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_prompt_updates.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.

---

## Acceptance Criteria

- [ ] All seven PromptState values and is_terminal semantics match M1.
- [ ] Existing HumanChannel subclasses remain instantiable; default update returns False without I/O.
- [ ] ResponseCallback returns Optional[PromptState] and its docstring agrees.
- [ ] PromptState resolves through parrot.human lazily and appears in both model/package exports.
- [ ] All task validation commands pass; ruff check passes on changed Python files; no unfinished placeholders remain.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_prompt_updates.py -q`

---

## Test Specification

Use the per-file test blueprints and scope cases above. Keep existing regressions, add negative/failure cases for the new contract, and use deterministic async doubles without external services. The feature-wide Validation Contract is cached once in the task index, not duplicated in each task.

---

## Agent Instructions

1. Use `$sdd-start TASK-6252` to provision the feature worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/hitl-update-adaptive-cards.json`.
3. Verify the Codebase Contract, implement only declared files, and run task validation.
4. Commit scoped implementation and use `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. It owns the Completion Note and active-to-completed move; do not move task files or fabricate completion evidence.

## Completion Note


- Task: TASK-6252
- Feature: hitl-update-adaptive-cards
- Implementation SHA: 29acec74f80105e3f740d0de39709cad5af7df46
- Closed at (UTC): 2026-12-08T19:18:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 116.0s · Tokens: 313694/3898 |
