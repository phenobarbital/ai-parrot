# TASK-6478: Release the pending reason entry on /cancel, cancellation and terminal resolution

**Feature**: FEAT-1032 — Telegram HITL reason flow: keep, expire and release pending comment state
**Spec**: `sdd/specs/fixgroup-a0c627655385.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6477
**Assigned-to**: unassigned
**Discovered-from**: `issue:e839a26328d7`

---

## Context

Implements spec §2 Overview item 5 for `issue:e839a26328d7`. This is the second half of Module 1.
TASK-6477 made the pending reason entry expire and stop being lost on failure. This task releases the entry
when its interaction goes away:
- `/cancel` dismisses it, even when no tracked interaction remains.
- `cancel_interaction` and the ✕ button drop the cancelled interaction's entry.
- A terminal `update_interaction` drops a strict hold.

Today `/cancel` with only a soft prompt pending is not handled at all. It falls through to the free-text
handler and is attached as the comment `"/cancel"`.

---

## Scope

**Ladder**: R7 · reuses `cancel_interaction` (telegram.py:324), `update_interaction` (telegram.py:1264), `PromptState.is_terminal` (models.py:103), `_live_comment` (TASK-6477) · est. ~40 LOC (of M1's ~110)

- Add the module constant `_COMMENT_DISMISSED_TEXT = "🛑 Comment prompt dismissed."`.
- Add `_drop_comment(chat_id, interaction_id, *, held_only=False) -> bool` exactly as in spec §3.
- `_has_pending_filter`: also true when `_live_comment(chat_id)` is not None.
- `_handle_cancel_command`: when no tracked interaction remains, dismiss a live entry and reply
  `_COMMENT_DISMISSED_TEXT`. Otherwise, after the existing loop, drop whatever entry is still pending.
- `cancel_interaction` and `_cancel_by_interaction`: `_drop_comment(chat_id, interaction_id)`.
- `update_interaction`: `_drop_comment(int(recipient), interaction_id, held_only=True)` when `state.is_terminal`,
  plus one docstring sentence.
- Add the 8 unit tests listed under Test Specification.

**NOT in scope**: anything TASK-6477 owns (expiry, Skip, routing, `_finalize_comment`). The wiki (TASK-6480). Any
change to `parrot/human/manager.py` or `channels/base.py`. A background sweeper (spec Known Shortcuts).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `_COMMENT_DISMISSED_TEXT`, `_drop_comment`, release points in the filter, `/cancel`, `cancel_interaction`, ✕ button, `update_interaction` |
| `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` | MODIFY | Add the release-point tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py — nothing new beyond TASK-6477's `import time` / `field`
from ..journal import HitlAuditUnavailable  # verified: telegram.py:35
from ..models import PromptState  # verified: telegram.py:41 (in the "from ..models import (...)" block)
# tests
from parrot.human.journal import HitlAuditUnavailable  # verified: packages/ai-parrot/src/parrot/human/journal.py:18
from parrot.human.models import PromptState  # verified: packages/ai-parrot/src/parrot/human/models.py:87
```

### Existing Signatures to Use
```python
# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py  (line numbers @ d36bcd8af4, before TASK-6477 shifted them)
_CANCEL_RETRY_TEXT = "⚠️ Cancellation not recorded. Please try again."  # line 65
def _has_pending_filter(self, message: "Message") -> bool:  # line 223 — returns bool(self._pending_by_chat.get(chat_id))
async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:  # line 324; "chat_id = int(recipient)" at 360
async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str], state: PromptState,
                             respondent: Optional[str] = None, decided_at: Optional[datetime] = None,
                             comment: Optional[str] = None) -> bool:  # line 1264; "if state.is_terminal:" at 1295; always returns False
async def _handle_cancel_command(self, message: "Message") -> None:  # line 1421; early return "if not pending:" at 1426;
    # cancel callback HitlAuditUnavailable → reply _CANCEL_RETRY_TEXT and raise (1436-1442); final reply at 1452-1454
async def _cancel_by_interaction(self, callback_query: "CallbackQuery", interaction_id: str, *, token: Optional[str] = None) -> None:  # line 1476
# Created by TASK-6477 (must be present before this task starts):
def _live_comment(self, chat_id: int) -> Optional[_PendingComment]: ...
# models.py
class PromptState(str, Enum):  # line 87 — APPROVED, REJECTED, COMPLETED, RECORDED, ESCALATED, EXPIRED, CANCELLED
    def is_terminal(self) -> bool:  # line 103 — False only for RECORDED and ESCALATED
```

### Does NOT Exist
- ~~`TelegramHumanChannel._drop_comment`~~ and ~~`_COMMENT_DISMISSED_TEXT`~~ — created here
- ~~`HumanChannel.clear_comment()`~~ or any manager-side hook — do not add one; the manager already calls `update_interaction` for terminal results (manager.py:462 → 545)
- ~~`manager.cancel_pending(...)` calling `update_interaction`~~ — do not rely on it; the ✕ and `/cancel` paths release the entry themselves

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._has_pending_filter",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel.cancel_interaction",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel.update_interaction",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._handle_cancel_command",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._cancel_by_interaction",
    "sym:packages/ai-parrot/src/parrot/human/models.py#PromptState.is_terminal"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Soft entries survive a terminal `update_interaction`. The decision itself resolves the interaction, and a late
  comment via `attach_comment` is the soft-mode contract (spec G4).
- In `_handle_cancel_command`, a `HitlAuditUnavailable` from the cancel callback still re-raises before the
  post-loop drop, so the hold stays for a retried `/cancel` (AC7).
- `_drop_comment` never raises; `update_interaction` still returns `False` always.

---

## Implementation Blueprint

### Steps (in order)
1. Add the constant and `_drop_comment` (blocks A, B). *Why*: every release point calls it.
2. Extend `_has_pending_filter` (block C). *Why*: otherwise `/cancel` with only a soft prompt pending never
   reaches `_handle_cancel_command` (AC6).
3. Add the release calls in `cancel_interaction`, `update_interaction` and `_cancel_by_interaction` (blocks D, E, G).
4. Rework the two exits of `_handle_cancel_command` (block F).
5. Add the tests (block H), then run the Validation Commands.

### `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` (MODIFY) — block A, constant
```python
# occurrences: 1 (verified: grep -c '_CANCEL_RETRY_TEXT = "⚠️ Cancellation not recorded. Please try again."' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# AFTER — insert below that line (TASK-6477 added two constants right after it; append after those)
_COMMENT_DISMISSED_TEXT = "🛑 Comment prompt dismissed."
```

### block B, `_drop_comment`
```python
# occurrences: 1 once TASK-6477 is merged (anchor: 'def _live_comment(self, chat_id: int) -> Optional[_PendingComment]:';
#   it does not exist before TASK-6477 — that is why this task depends on it)
# AFTER — insert directly below the whole _live_comment method
    def _drop_comment(self, chat_id: int, interaction_id: str, *, held_only: bool = False) -> bool:
        """Remove the chat's pending entry when it belongs to interaction_id.

        With held_only=True only a strict hold (held is not None) is removed. Returns True when an
        entry was removed. Never raises.
        """
        pending = self._awaiting_comment.get(chat_id)
        if pending is None or pending.interaction_id != interaction_id:
            return False
        if held_only and pending.held is None:
            return False
        del self._awaiting_comment[chat_id]
        return True
```

### block C, `_has_pending_filter`
```python
# occurrences: 1 (verified: grep -c 'def _has_pending_filter(self, message: "Message") -> bool:' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE the method (verified: telegram.py:223-225) with:
    def _has_pending_filter(self, message: "Message") -> bool:
        """Filter: only handle /cancel when there is something to cancel (an interaction or a reason prompt)."""
        chat_id = message.chat.id
        return bool(self._pending_by_chat.get(chat_id)) or self._live_comment(chat_id) is not None
```

### block D, `cancel_interaction`
```python
# occurrences: 1 (verified: grep -c '# Prune the in-memory delivery mapping for this recipient; durable' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# BEFORE — insert above that comment (verified: telegram.py:365), after the awaiting-text cleanup that starts at
#   '# Clean up awaiting text if applicable' (telegram.py:359)
        # FEAT-1032: a cancelled interaction no longer takes a reason
        self._drop_comment(chat_id, interaction_id)

```

### block E, `update_interaction`
```python
# occurrences: 1 (verified: grep -c 'if state.is_terminal:' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# AFTER — the "if state.is_terminal:" block (verified: telegram.py:1295-1299) gains, as its last statement:
            # FEAT-1032: resolution releases a strict reason hold; soft prompts stay for late comments
            self._drop_comment(int(recipient), interaction_id, held_only=True)
# and the docstring's first paragraph gains: "A terminal state also releases a strict reason hold for the recipient."
```

### block F, `_handle_cancel_command`
```python
# occurrences: 1 (verified: grep -c 'async def _handle_cancel_command(self, message: "Message") -> None:' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE the early-return block (verified: telegram.py:1426-1428):
        if not pending:
            self._awaiting_text.pop(chat_id, None)
            # FEAT-1032: only a reason prompt is left — dismiss it; "/cancel" is never attached as a comment
            if self._live_comment(chat_id) is not None:
                self._awaiting_comment.pop(chat_id, None)
                await message.reply(_COMMENT_DISMISSED_TEXT)
            return  # Filter should prevent the empty case, but be defensive.
# and, BEFORE the final reply 'f"🛑 Cancelled {cancelled} pending interaction(s)."' (verified: telegram.py:1452-1454):
        # FEAT-1032: any reason prompt still pending for this chat goes with the rest
        self._awaiting_comment.pop(chat_id, None)
```
**Why**: the loop's `cancel_interaction` already drops the entries of the interactions it cancels (block D). The post-loop
pop covers a soft prompt whose interaction was untracked after its decision. A `HitlAuditUnavailable` raised inside the
loop never reaches it, so the hold survives for a retried `/cancel`.

### block G, `_cancel_by_interaction`
```python
# occurrences: 1 (verified: grep -c '# Clean up awaiting-text for this chat if it was the target' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# BEFORE — insert above that comment (verified: telegram.py:1517)
        self._drop_comment(chat_id, interaction_id)

```

### `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` (MODIFY) — block H
```python
# APPEND at the end of the file (after TASK-6477's TestPendingCommentLifecycle). Add "from parrot.human.models import PromptState"
# to the models import if TASK-6477 did not already.
class TestPendingCommentRelease:
    """FEAT-1032 — /cancel, cancellation and resolution release the pending reason entry."""

    @pytest.mark.asyncio
    async def test_cancel_dismisses_soft_comment(self, channel, mock_message):
        # FILL IN: soft entry for 12345, no _pending_by_chat entry; assert channel._has_pending_filter(mock_message);
        #   await channel._handle_cancel_command(mock_message); entry gone; reply called with _COMMENT_DISMISSED_TEXT (AC6)
        pass

    # FILL IN: the other 7 tests of the Test Specification table below, one method each.
    #   Set channel.redis.get = AsyncMock(return_value=None) before calling cancel_interaction paths.
```

### FILL IN checklist
- [ ] The 8 test bodies in `TestPendingCommentRelease`; bounded by AC6–AC9
- [ ] Import `_COMMENT_DISMISSED_TEXT` from `parrot.human.channels.telegram` in the test file

---

## Acceptance Criteria

- [ ] Spec AC6–AC9 hold, each shown by a test below
- [ ] All of `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` passes, TASK-6477's tests included
- [ ] No linting errors: `ruff check packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py`
- [ ] `parrot/human/manager.py` and `channels/base.py` untouched

---

## Validation Commands

- `pytest packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py -q`

---

## Test Specification

| Test (class `TestPendingCommentRelease`) | AC | Setup → expectation |
|---|---|---|
| `test_cancel_dismisses_soft_comment` | AC6 | soft entry, nothing tracked → `_has_pending_filter` True; `_handle_cancel_command` removes it and replies `_COMMENT_DISMISSED_TEXT` |
| `test_cancel_command_clears_strict_hold` | AC7 | `_track_pending(12345, "i1")` + strict hold for `i1`, `_cancel_callback` AsyncMock(True) → entry removed |
| `test_cancel_audit_failure_keeps_hold` | AC7 | same, `_cancel_callback` raises `HitlAuditUnavailable` → raises; entry kept |
| `test_cancel_interaction_drops_only_matching_comment` | AC8 | entry for `i1`; `cancel_interaction("i2", "12345")` → kept; `cancel_interaction("i1", "12345")` → removed |
| `test_callback_cancel_drops_comment` | AC8 | entry for `i1`; `await channel._cancel_by_interaction(mock_callback_query, "i1")` → removed |
| `test_terminal_update_drops_strict_hold` | AC9 | strict hold for `i1`; `update_interaction("i1", "12345", delivery_id=None, state=PromptState.CANCELLED)` → removed; returns False |
| `test_terminal_update_keeps_soft_comment` | AC9 | soft entry for `i1`; `state=PromptState.APPROVED` → kept |
| `test_nonterminal_update_keeps_hold` | AC9 | strict hold; `state=PromptState.RECORDED` → kept |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug fixgroup-a0c627655385 --feature-id FEAT-1032`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/fixgroup-a0c627655385.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/fixgroup-a0c627655385.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands with
   `PYTHONPATH=<wt>/packages/ai-parrot-integrations/src:<wt>/packages/ai-parrot/src` (the shared venv imports the main checkout otherwise)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6478 fixgroup-a0c627655385 verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6478
- Feature: fixgroup-a0c627655385
- Implementation SHA: 01ae0a72888d3016ac99eac071d424d76ceab07a
- Closed at (UTC): 2026-12-15T02:17:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 211.6s · Tokens: 1483768 in / 7043 out |
