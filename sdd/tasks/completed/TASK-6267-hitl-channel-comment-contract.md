# TASK-6267: Channel base contract — comment on resolved prompts and late comments

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. Two channel-facing hooks that the manager (phase 2) and the Teams / Telegram
channels (phase 2) build on:

- `HumanChannel.update_interaction(..., comment=)` lets every synced approver's resolved prompt show
  the deciding reason (FEAT-993 resolved cards).
- `HumanChannel.register_comment_handler(callback)` lets a channel deliver a comment that arrives
  *after* the decision was recorded (Telegram's "record now, reason afterwards") to
  `HumanInteractionManager.attach_comment`.

Both follow the `register_cancel_handler` pattern: a default no-op in the base class; channels that
need them override and store the callback (spec §7 Patterns to Follow).

---

## Scope

**Ladder**: R6 · reuses `HumanChannel.update_interaction` (channels/base.py:170), `register_cancel_handler` pattern (:214), `ResponseCallback` alias (:47) · est. 25 LOC

- Add the type alias `CommentCallback` after `ResponseCallback`.
- Add the keyword-only parameter `comment: Optional[str] = None` to `HumanChannel.update_interaction`
  (default body unchanged: returns `False`), and document it.
- Add the non-abstract `HumanChannel.register_comment_handler(callback)` (default no-op).
- Write `packages/ai-parrot/tests/human/channels/test_channel_comment_contract.py`.

**NOT in scope**:
- Overriding these in `TeamsHumanChannel` / `TelegramHumanChannel`: phase 2 (M5, M6).
- Calling them from the manager (`_update_prompts(comment=)`, `startup()` wiring): phase 2 (M2).
- Any other channel (web, CLI): they keep the default no-op.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/channels/base.py` | MODIFY | `CommentCallback`, `update_interaction(comment=)`, `register_comment_handler` |
| `packages/ai-parrot/tests/human/channels/test_channel_comment_contract.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `a0e824922a` (origin/dev).

### Verified Imports
```python
from parrot.human.channels.base import HumanChannel, ResponseCallback, CancelCallback   # channels/base.py:50/47/42
from parrot.human.models import HumanInteraction, PromptState                           # models.py:543/87
# channels/base.py:2  — from __future__ import annotations
# channels/base.py:6  — from typing import TYPE_CHECKING, Awaitable, Callable, ClassVar, Optional
# channels/base.py:9  — (TYPE_CHECKING) from ..models import ChoiceOption, HumanInteraction, HumanResponse, PromptState
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/channels/base.py
CancelCallback = Callable[[str, str], Awaitable[bool]]                               # line 42
ResponseCallback = Callable[["HumanResponse"], Awaitable[Optional["PromptState"]]]   # line 47

class HumanChannel(ABC):                                                             # line 50
    async def update_interaction(                                                    # line 170
        self, interaction_id: str, recipient: str, *, delivery_id: Optional[str], state: "PromptState",
        respondent: Optional[str] = None,
        decided_at: Optional[datetime] = None,                                       # line 178
    ) -> bool:
        # docstring Args end with: `            decided_at: When the state was reached (UTC).`   line 191
        return False
    @abstractmethod
    async def register_response_handler(self, callback: ResponseCallback) -> None    # line 201
    async def register_cancel_handler(self, callback: CancelCallback) -> None        # line 214 (docstring-only body: a no-op)
    # ── Introspection ─────────────────────────────────────────────────────          line 232 (section comment after it)

# packages/ai-parrot/tests/human/test_prompt_updates.py:12
class MinimalChannel(HumanChannel):   # implements only the abstract interface — pattern for the new test
```

### Does NOT Exist
- ~~`CommentCallback`~~, ~~`HumanChannel.register_comment_handler`~~ — this task adds them
- ~~`HumanChannel.update_interaction(comment=...)`~~ — this task adds the parameter
- ~~`HumanInteractionManager.attach_comment`~~ — phase 2 (M2); this task only declares the callback type it will satisfy
- ~~an abstract `register_comment_handler`~~ — it must NOT be abstract: every existing channel (web, CLI, Teams, Telegram, third-party subclasses) must keep instantiating

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/channels/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/channels/test_channel_comment_contract.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel",
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel.update_interaction",
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel.register_cancel_handler"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Non-abstract defaults only (AC12): adding an abstract method would break every subclass.
- `comment` is keyword-only, after `decided_at`, so existing positional/keyword callers keep working.
- `TeamsHumanChannel.update_interaction` (ai-parrot-integrations `teams.py:738`) overrides this method
  without `comment` until phase 2. That is safe because the phase-2 manager passes `comment=` only when
  a comment exists (spec §3 M2 skeleton, `_update_prompts`).
- Tests: `PYTHONPATH=packages/ai-parrot/src pytest …`.

### References in Codebase
- `packages/ai-parrot/src/parrot/human/channels/base.py:214` — `register_cancel_handler`: the docstring-only no-op pattern to copy.
- `packages/ai-parrot/tests/human/test_prompt_updates.py:12-55` — `MinimalChannel` and `test_update_interaction_default_is_noop`.

---

## Implementation Blueprint

### Steps (in order)
1. Add `CommentCallback` below `ResponseCallback` — *why*: the manager's `attach_comment(interaction_id, respondent, response_id, comment) -> bool` must have a named type channels can annotate against.
2. Add `comment` to `update_interaction`'s signature and docstring — *why*: resolved cards show "Reason: …" (spec G5, AC19 in phase 2).
3. Add `register_comment_handler` after `register_cancel_handler` — *why*: `startup()` (phase 2) wires `attach_comment` into every channel next to the response and cancel handlers.
4. Write the tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/human/channels/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'ResponseCallback = Callable\[\["HumanResponse"\], Awaitable\[Optional\["PromptState"\]\]\]' base.py)
# AFTER — insert below `ResponseCallback = Callable[["HumanResponse"], Awaitable[Optional["PromptState"]]]` (verified: base.py:47)

# Signature of the late-comment callback registered by HumanInteractionManager
# (FEAT-996): ``(interaction_id, respondent, response_id, comment)`` → True when
# the comment was attached to that respondent's recorded decision.
CommentCallback = Callable[[str, str, str, str], Awaitable[bool]]
```
```python
# occurrences: 1 (verified: grep -c '        decided_at: Optional\[datetime\] = None,' base.py)
# AFTER — insert below `        decided_at: Optional[datetime] = None,` (verified: base.py:178)
        comment: Optional[str] = None,
```
```python
# occurrences: 1 (verified: grep -c '            decided_at: When the state was reached (UTC).' base.py)
# AFTER — insert below `            decided_at: When the state was reached (UTC).` (verified: base.py:191)
            comment: The deciding rationale to display, when the decision carried one (FEAT-996).
```
```python
# occurrences: 1 (verified: grep -c '    # ── Introspection' base.py)
# BEFORE — insert above `    # ── Introspection ─────…` (verified: base.py:232), i.e. after register_cancel_handler's docstring
    async def register_comment_handler(
        self,
        callback: CommentCallback,
    ) -> None:
        """Register a callback that attaches a late comment to a recorded decision.

        The callback is :meth:`HumanInteractionManager.attach_comment`. It takes
        ``(interaction_id, respondent, response_id, comment)`` and returns ``True``
        when the comment was attached.

        Default implementation is a no-op; channels that collect the comment after
        the decision is recorded (Telegram) override this and store the callback.
        """
```
**Why this shape**: identical to `register_cancel_handler` (docstring-only body, keyword parameter
named `callback`), so the manager can call every channel uniformly.

### `packages/ai-parrot/tests/human/channels/test_channel_comment_contract.py` (CREATE)
```python
"""FEAT-996 channel base contract: comment on resolved prompts, late-comment handler."""
from __future__ import annotations

from typing import Optional

from parrot.human.channels.base import CommentCallback, HumanChannel, ResponseCallback
from parrot.human.models import HumanInteraction, PromptState


class MinimalChannel(HumanChannel):
    """Implements only the abstract interface (pattern: tests/human/test_prompt_updates.py)."""

    async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
        return True

    async def send_notification(self, recipient: str, message: str) -> Optional[bool]:
        return True

    async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:
        return True

    async def register_response_handler(self, callback: ResponseCallback) -> None:
        return None


async def test_base_channel_comment_defaults() -> None:
    """update_interaction(comment=…) returns False; register_comment_handler is a no-op."""
    channel = MinimalChannel()
    # FILL IN: await channel.update_interaction("i1", "r1", delivery_id=None, state=PromptState.REJECTED,
    #          respondent="ana", comment="budget") is False — AC12
    # FILL IN: a recording async callback passed to register_comment_handler is never called and the call
    #          returns None — AC12


def test_comment_callback_alias_is_exported() -> None:
    """CommentCallback is importable from the base module."""
    assert CommentCallback is not None
```

### FILL IN checklist
- [ ] `test_base_channel_comment_defaults` — both assertions; bounded by AC12

---

## Acceptance Criteria

- [ ] Spec AC12 (channel part): `HumanChannel` exposes `register_comment_handler` (default no-op) and
      `update_interaction(comment=)`; the base default still returns `False`.
- [ ] A subclass implementing only the abstract interface still instantiates.
- [ ] `test_prompt_updates.py` passes unchanged.
- [ ] `ruff check` clean on `channels/base.py` and the new test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/channels/test_channel_comment_contract.py -q`
- `pytest packages/ai-parrot/tests/human/test_prompt_updates.py -q`

---

## Test Specification

See the test block in the Implementation Blueprint (`test_base_channel_comment_defaults` is the spec §4 M3 test).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug reject-reason-adaptive-card --feature-id FEAT-996`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** — re-run `grep -c` for every anchor before editing
5. **Update status** in `sdd/tasks/index/reject-reason-adaptive-card.json` → `"in-progress"`
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6267 reject-reason-adaptive-card verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6267
- Feature: reject-reason-adaptive-card
- Implementation SHA: c0fd07121c0ff2984d9126ce769bdf1883f50a35
- Closed at (UTC): 2026-12-09T12:45:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 333s · Tokens: n/a |
