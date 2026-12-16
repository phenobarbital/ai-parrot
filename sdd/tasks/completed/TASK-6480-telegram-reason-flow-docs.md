# TASK-6480: Documentation — Telegram reason flow in hitl-decision-comments

**Feature**: FEAT-1032 — Telegram HITL reason flow: keep, expire and release pending comment state
**Spec**: `sdd/specs/fixgroup-a0c627655385.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6477, TASK-6478
**Assigned-to**: unassigned
**Discovered-from**: `issue:e839a26328d7`

---

## Context

Spec §10 (`docs.policy: required`): `wiki/integrations/hitl-decision-comments.md` must describe the Telegram behaviour that TASK-6477 and TASK-6478 add.
Spec Module 2, AC14.

---

## Scope

**Ladder**: R6 · reuses `wiki/integrations/hitl-decision-comments.md` § Telegram (line 94) and § Gotchas (line 113) · est. ~12 lines (docs)

- In § Channels → Telegram, add bullets for:
  - expiry: `comment_reply_ttl`, default 900 s, overridable per subclass; an expired strict hold submits nothing, and the
    decision button can be tapped again
  - `/cancel` dismisses a pending reason prompt
  - a terminal resolution (timeout, another respondent, cancellation) releases a strict hold
  - Skip only clears the prompt it belongs to
  - when a free-text prompt is also open in the chat, only a reply that quotes the reason prompt counts as the reason
  - a failed strict submit (audit unavailable or not recorded) keeps the hold; the human sends the reason again
- In § Gotchas, update the "Telegram in-memory state" bullet: the hold is still lost on restart, and it now also
  expires after `comment_reply_ttl`.

**NOT in scope**: other channels' sections; the Teams/audit pages; code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/integrations/hitl-decision-comments.md` | MODIFY | Telegram section and the in-memory-state gotcha |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# documentation only — no imports
```

### Existing Signatures to Use
```python
# wiki/integrations/hitl-decision-comments.md
# line 94:  "### Telegram" — two bullets today (soft / strict + required)
# line 113: "## Gotchas" — first bullet "**Telegram in-memory state**: ..."
# Symbols documented (created by TASK-6477 / TASK-6478 in telegram.py):
TelegramHumanChannel.comment_reply_ttl: float = 900.0
```

### Does NOT Exist
- ~~A Redis-backed pending reason store~~ — deferred by the spec; do not document persistence
- ~~A configuration key or env var for the TTL~~ — it is a class attribute only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/integrations/hitl-decision-comments.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read `sdd/templates/techwiki-page.md` for the page conventions, and keep the page's existing frontmatter.
   *Why*: `parrot sdd techwiki check` validates against it.
2. Extend § Telegram (block A) and rewrite the gotcha bullet (block B). *Why*: AC14.
3. Run the Validation Command.

### `wiki/integrations/hitl-decision-comments.md` (MODIFY) — block A
```markdown
<!-- occurrences: 1 (verified: grep -c '### Telegram' wiki/integrations/hitl-decision-comments.md) -->
<!-- AFTER — append below the two existing bullets of "### Telegram" (verified: hitl-decision-comments.md:94-97) -->
- FILL IN: one bullet each for expiry (comment_reply_ttl, 900 s), /cancel, release on resolution, bound Skip,
  reply-quote routing next to an open free-text prompt, and the retained hold after a failed strict submit
  — bounded by spec §2 Overview items 3–7; describe behaviour, not code
```

### block B
```markdown
<!-- occurrences: 1 (verified: grep -c 'Telegram in-memory state' wiki/integrations/hitl-decision-comments.md) -->
<!-- REPLACE the bullet starting "- **Telegram in-memory state**" (verified: hitl-decision-comments.md:115) -->
- FILL IN: keep the restart caveat and add that an unanswered prompt or hold expires after comment_reply_ttl
```

### FILL IN checklist
- [ ] Telegram bullets; bounded by spec §2 items 3–7
- [ ] Gotcha bullet; bounded by spec Non-Goals (no persistence)

---

## Acceptance Criteria

- [ ] Spec AC14: the page documents AC5–AC11 behaviour
- [ ] `parrot sdd techwiki check --spec sdd/specs/fixgroup-a0c627655385.spec.md --root .` passes

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/fixgroup-a0c627655385.spec.md --root .`

---

## Test Specification

Documentation task: the techwiki check is the test.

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
9. **Close the task** with `parrot sdd task close TASK-6480 fixgroup-a0c627655385 verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6480
- Feature: fixgroup-a0c627655385
- Implementation SHA: 40524bdd0249c00e29276273f2fb2a2a2321906a
- Closed at (UTC): 2026-12-15T02:18:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 51.0s · Tokens: 374027 in / 1138 out |
