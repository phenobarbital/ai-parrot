# TASK-6479: Provenance test helper builds a channel with the FEAT-996 attributes

**Feature**: FEAT-1032 — Telegram HITL reason flow: keep, expire and release pending comment state
**Spec**: `sdd/specs/fixgroup-a0c627655385.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:150ca340e084`

---

## Context

`TestTelegramProvenance::test_reprompt_during_receipt_keeps_new_prompt_state` is red on `origin/dev` (`d36bcd8af4`):
`AttributeError: 'TelegramHumanChannel' object has no attribute '_awaiting_comment'`. The `_telegram_channel` helper
builds the channel with `__new__` and sets every instance attribute by hand. FEAT-996 (PR #2395) added
`_awaiting_comment` and `_comment_callback` to `TelegramHumanChannel.__init__`, and `_handle_text_reply` now reads
`_awaiting_comment` first, so the helper's channel crashes. The test is in this feature's Validation Contract
(spec §4), so it must be green. Spec Module 3, goal G7, AC13.

---

## Scope

**Ladder**: R6 · reuses `_telegram_channel` (test_hitl_audit_channels.py:299) · est. 0 LOC (test-only, 2 lines)

- Set `channel._awaiting_comment = {}` and `channel._comment_callback = None` in `_telegram_channel`.

**NOT in scope**: any production code; any other test in the file; `telegram.py` (TASK-6477/6478).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` | MODIFY | Two attribute lines in `_telegram_channel` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# nothing new — the helper already imports TelegramHumanChannel
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/human/test_hitl_audit_channels.py
def _telegram_channel(redis: _TelegramRedis) -> TelegramHumanChannel:  # line 299 — builds via __new__; last attribute line 312: channel._pending_by_chat = {}
# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py
self._awaiting_comment: Dict[int, _PendingComment] = {}  # line 148 (in __init__)
self._comment_callback: Optional[CommentCallback] = None  # line 149 (in __init__)
```

### Does NOT Exist
- ~~A shared Telegram channel factory fixture for these tests~~ — the helper is local to this file; do not add a conftest fixture

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/human/test_hitl_audit_channels.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/human/test_hitl_audit_channels.py#_telegram_channel"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the two attribute lines (block A). *Why*: mirror `TelegramHumanChannel.__init__` so `_handle_text_reply` finds them.
2. Run the Validation Command. The whole file must pass, including `test_reprompt_during_receipt_keeps_new_prompt_state`.

### `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` (MODIFY) — block A
```python
# occurrences: 1 (verified: grep -c 'channel._pending_by_chat = {}' packages/ai-parrot/tests/human/test_hitl_audit_channels.py)
# AFTER — insert below 'channel._pending_by_chat = {}' (verified: test_hitl_audit_channels.py:312)
    channel._awaiting_comment = {}
    channel._comment_callback = None
```
**Why**: these are the two FEAT-996 instance attributes the helper misses. Everything else in it already mirrors `__init__`.

### FILL IN checklist
- [ ] none — the block is complete

---

## Acceptance Criteria

- [ ] Spec AC13: `test_hitl_audit_channels.py::TestTelegramProvenance::test_reprompt_during_receipt_keeps_new_prompt_state` passes
- [ ] The whole file passes, run from `packages/ai-parrot` with `PYTHONPATH` set to the worktree sources
- [ ] No linting errors: `ruff check packages/ai-parrot/tests/human/test_hitl_audit_channels.py`

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_channels.py -q`

---

## Test Specification

No new test. The existing `TestTelegramProvenance::test_reprompt_during_receipt_keeps_new_prompt_state` is the check:
red before this change, green after.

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
9. **Close the task** with `parrot sdd task close TASK-6479 fixgroup-a0c627655385 verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6479
- Feature: fixgroup-a0c627655385
- Implementation SHA: 389cb8ef57f18f0542332386fa8df43b57aaa454
- Closed at (UTC): 2026-12-15T02:11:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 51.9s · Tokens: 208395 in / 1822 out |
