# TASK-6407: Documentation — wiki/memory/agent-brain.md, wiki/memory/dream-cycle.md

**Feature**: FEAT-1024 — the agent brain fails closed on privacy and erasure
**Spec**: `sdd/specs/dream-brain-tech-debt.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6405, TASK-6406
**Assigned-to**: unassigned
**Discovered-from**: `issue:6a55618dbac5`

---

## Context

Both pages describe the old rules: only an explicit `personal_data: true` stops a page, and
`forget_derived` returns the deleted ids. After TASK-6405 and TASK-6406 a missing decision also stops
it, and a failed deletion raises (spec §10).

---

## Scope

**Ladder**: R6 · reuses the existing sections of both pages · est. 12 LOC

- `agent-brain.md`: the privacy rule, "Forget Derived Pages", the "Personal data is self-reported" gotcha.
- `dream-cycle.md`: step 3 (distill).

**NOT in scope**: any other section, any code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/memory/agent-brain.md` | MODIFY | three places |
| `wiki/memory/dream-cycle.md` | MODIFY | step 3 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — documentation only.

### Existing Signatures to Use
```python
# behaviour to describe, after TASK-6405 and TASK-6406
class DistilledKnowledge(BaseModel): ...     # packages/ai-parrot/src/parrot/memory/dream/models.py — personal_data required, strict boolean
async def forget_derived(self, tenant_id, episodes) -> list[str]: ...  # packages/ai-parrot/src/parrot/memory/dream/service.py — raises RuntimeError
```

### Does NOT Exist
- ~~a setting to accept a reply without `personal_data`~~
- ~~a separate report counter for such replies~~ — they are counted in `groups_skipped`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/memory/agent-brain.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/memory/dream-cycle.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DistilledKnowledge",
    "sym:packages/ai-parrot/src/parrot/memory/dream/service.py#BrainService"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep the surrounding lists and line width. Do not name private functions.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the four places below — *why*: an operator who sees `groups_skipped` grow must find the reason.

### `wiki/memory/agent-brain.md` (MODIFY — "What is consolidated")
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '- The prompt forbids personal data. A group the model flags' wiki/memory/agent-brain.md) -->
<!-- AFTER — insert below the list item that starts with that text and ends with `groups_rejected_privacy`. -->
- The decision must be explicit. A reply without `personal_data`, or with anything but `true` or
  `false`, is refused: no page is written, the report counts the group in `groups_skipped`, and its
  episodes are retried in a later cycle. The log names the invalid field, never the reply's text.
```

### `wiki/memory/agent-brain.md` (MODIFY — "Forget Derived Pages")
```markdown
<!-- occurrences: 1 (verified: grep -cF 'deleted_page_ids = await brain_service.forget_derived(tenant_id, episodes)' wiki/memory/agent-brain.md) -->
<!-- In the code block (agent-brain.md:151) rename `deleted_page_ids` to `removed_page_ids`. AFTER the code block's closing fence, insert: -->
It returns the ids that no longer exist, whether it deleted them or they were already gone. If a page
cannot be deleted it raises `RuntimeError` naming the ids left, after trying all the others. Call it
again to retry.
```

### `wiki/memory/agent-brain.md` (MODIFY — "Gotchas")
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '- **Personal data is self-reported**' wiki/memory/agent-brain.md) -->
<!-- APPEND to the end of that line (agent-brain.md:203): -->
. A missing answer is refused, but a wrong `false` is not detected
```

### `wiki/memory/dream-cycle.md` (MODIFY — step 3)
```markdown
<!-- occurrences: 1 (verified: grep -cF 'model flags `personal_data: true` is **not archived**.' wiki/memory/dream-cycle.md) -->
<!-- AFTER the sentence ending `is **not archived**.` (dream-cycle.md:52) insert, rewrapping the paragraph: -->
A reply without an explicit `personal_data` is refused and its group retried later. An unknown category becomes `note`.
```

### FILL IN checklist
- None.

---

## Acceptance Criteria

- [ ] `agent-brain.md` states that a missing or non-boolean flag is refused and retried, and that `forget_derived` raises on a failed deletion (spec AC8)
- [ ] `dream-cycle.md` states the same refusal and the category fallback
- [ ] `parrot sdd techwiki check --spec sdd/specs/dream-brain-tech-debt.spec.md --root .` reports both pages as present

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_runner_privacy.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`

---

## Test Specification

No new tests: documentation only. The commands above confirm the documented behaviour.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dream-brain-tech-debt --feature-id FEAT-1024`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/dream-brain-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/dream-brain-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6407 dream-brain-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6407
- Feature: dream-brain-tech-debt
- Implementation SHA: 67d51211da6d8861bc0c4ece489084e23c912674
- Closed at (UTC): 2026-12-14T16:21:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 82s · Tokens: 453491 in / 1734 out |
