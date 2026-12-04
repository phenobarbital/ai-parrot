# TASK-6012: Documentation — wiki/memory/durable-conversation-memory.md

**Feature**: FEAT-957 — AbstractBot fixes: terminal invalid-index hydration and a visible wrapper BLOCK
**Spec**: `sdd/specs/bots-abstract-fixes-2.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6009
**Assigned-to**: unassigned
**Discovered-from**: `issue:d92d8b354d1e`

---

## Context

Spec §10 / Module 4. The hydration outcome table of the durable-conversation-memory page lists three errors.
TASK-6009 adds a fourth, `HydrationInvalidError`.

---

## Scope

**Ladder**: R6 · reuses `wiki/memory/durable-conversation-memory.md:121` · est. 0 LOC

- Add one row to the outcome table and correct the sentence under it.

**NOT in scope**: any other wiki page; any source file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/memory/durable-conversation-memory.md` | MODIFY | one table row, one sentence |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.hydration import HydrationInvalidError  # created by TASK-6009
```

### Existing Signatures to Use
```text
wiki/memory/durable-conversation-memory.md:121
| `HydrationNotReadyError` | the chronological index is not backfilled | a `pending` history; retried and merged on a later round |
wiki/memory/durable-conversation-memory.md:125
The three errors derive from `HydrationError`. A backend failure, a deleted session and a not-ready index are never converted into `None` or an empty list.
```

### Does NOT Exist
- ~~a separate wiki page for hydration errors~~ — the table in this page is the only place.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/memory/durable-conversation-memory.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- `packages/ai-parrot/tests/docs/test_durable_memory_docs.py` reads this page: keep every existing row and
  heading as it is.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the new row below the `HydrationNotReadyError` row — *why*: it is that error's subclass.
2. Rewrite the sentence at line 125 — *why*: there are four errors now.

### `wiki/memory/durable-conversation-memory.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'the chronological index is not backfilled' wiki/memory/durable-conversation-memory.md) -->
<!-- AFTER — insert below the `HydrationNotReadyError` row (verified: durable-conversation-memory.md:121) -->
| `HydrationInvalidError` | the chronological index is invalid (a turn with a missing or unparseable timestamp) | an `invalid` history; the round proceeds, and hydration is not retried until that history expires |

<!-- occurrences: 1 (verified: grep -c 'The three errors derive from' wiki/memory/durable-conversation-memory.md) -->
<!-- REPLACE the sentence at durable-conversation-memory.md:125 -->
The four errors derive from `HydrationError`; `HydrationInvalidError` is a subclass of `HydrationNotReadyError`. A backend failure, a deleted session and a not-ready index are never converted into `None` or an empty list.
```
**Why**: the page is the reference for what each hydration outcome does to the round.

### FILL IN checklist
- none

---

## Acceptance Criteria

- [ ] The table lists `HydrationInvalidError` (AC9)
- [ ] `parrot sdd techwiki check --spec sdd/specs/bots-abstract-fixes-2.spec.md --root .` passes
- [ ] The validation command passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/docs/test_durable_memory_docs.py -q`

---

## Test Specification

No new test; the existing docs test must stay green.

---

## Agent Instructions

1. Work in the feature worktree; TASK-6009 must be `done`.
2. Apply the two edits; run the validation command and the techwiki check.
3. Commit only the wiki page.

---

## Completion Note

Done in `60115a9db0`. One table row and one sentence in `wiki/memory/durable-conversation-memory.md`. `test_durable_memory_docs.py` and `parrot sdd techwiki check` pass.

Validation contract run in the worktree (2026-12-04): 88 passed, 12 skipped.
