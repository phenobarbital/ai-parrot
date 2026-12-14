# TASK-6410: Documentation — wiki/memory/agent-brain.md

**Feature**: FEAT-1026 — brain reads honour a pending forget
**Spec**: `sdd/specs/dream-service-tech-debt.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6408, TASK-6409
**Assigned-to**: unassigned
**Discovered-from**: `issue:dbf2d9a793f3`

---

## Context

The page still says that a forgotten page stays readable until the next drain, and it does not say who has
to handle the error FEAT-1024 added to `forget_derived`. The audit that issue asked for is done: there is no
caller in this repository, in the 21 sibling projects, or in the installed packages (spec §2). What is left
is to write the contract down.

---

## Scope

**Ladder**: R6 · reuses the existing sections of the page · est. 16 LOC

- "Administrator Tools": the reads create no scope; what the new count means.
- "Forget Derived Pages": who calls `forget_derived`, and when a page stops being readable.

**NOT in scope**: any other section or page, any code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/memory/agent-brain.md` | MODIFY | five places |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — documentation only.

### Existing Signatures to Use
```python
# behaviour to describe, after TASK-6408 and TASK-6409
async def pending_forgotten_pages(self, tenant_id: str) -> frozenset[str]: ...   # packages/ai-parrot/src/parrot/memory/dream/service.py
async def forget_derived(self, tenant_id, episodes) -> list[str]: ...            # packages/ai-parrot/src/parrot/memory/dream/service.py — raises RuntimeError
```

### Does NOT Exist
- ~~a caller of `forget_derived` in AI-Parrot outside tests~~
- ~~a setting to turn the hiding off~~

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/memory/agent-brain.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/service.py#BrainService",
    "sym:packages/ai-parrot/src/parrot/memory/dream/toolkit.py#BrainAdminToolkit"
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
1. Make the five edits below — *why*: an operator must know what a forget guarantees, and what it does not.

### `wiki/memory/agent-brain.md` (MODIFY — Administrator Tools)
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '# - brain_admin_cycle_status()  — lease held, known tenants, per-scope state' wiki/memory/agent-brain.md) -->
<!-- REPLACE this line (agent-brain.md:143) with the block below -->
# - brain_admin_cycle_status()  — lease held, per-scope state, forgotten pages still to delete
```

### `wiki/memory/agent-brain.md` (MODIFY — Administrator Tools)
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '### Forget Derived Pages' wiki/memory/agent-brain.md) -->
<!-- BEFORE — insert above it (agent-brain.md:147); keep the blank lines -->
`search`, `list_pages` and `read_page` never create a scope: an unknown tenant id gives an empty result.
(The agent's own search does create it; that is how the scheduler learns a tenant.) A
`pending_forgotten_pages` count that stays above zero in `cycle_status` means the deletion of those
pages keeps failing, or no process holds the scheduler lease.
```

### `wiki/memory/agent-brain.md` (MODIFY — Forget Derived Pages)
```markdown
<!-- occurrences: 1 (verified: grep -cF -- 'cannot be deleted it raises `RuntimeError` naming the ids left, after trying all the others. Call it' wiki/memory/agent-brain.md) -->
<!-- REPLACE these lines (agent-brain.md:158-159) -->
cannot be deleted it raises `RuntimeError` naming the ids left, after trying all the others. Call it
again to retry.
<!-- WITH -->
cannot be deleted it raises `RuntimeError` naming the ids left, after trying all the others. Call it
again to retry. AI-Parrot itself never calls it: the memory mixin only checks that a brain service
offers it. Code that does call it has to catch that error and retry.
```

### `wiki/memory/agent-brain.md` (MODIFY — the list after "The agent's own brain then removes")
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '- a derived page stays readable until the next drain, a few minutes, and only while the agent runs;' wiki/memory/agent-brain.md) -->
<!-- REPLACE this line (agent-brain.md:198) with the block below -->
- a derived page is hidden from every read, the agent's search and the administrator tools alike, as
  soon as its episodes are marked `forgotten`. Its text stays in `wiki.db` until a drain deletes it,
  which takes a few minutes and a running agent;
- a read that cannot list the forgotten episodes shows nothing: the agent's search returns no brain
  knowledge, and an administrator read fails;
```

### `wiki/memory/agent-brain.md` (MODIFY — the paragraph after that list)
```markdown
<!-- occurrences: 1 (verified: grep -cF -- 'another backend logs one WARNING and its derived pages are not removed.' wiki/memory/agent-brain.md) -->
<!-- REPLACE this line (agent-brain.md:205) with the block below -->
another backend logs one WARNING and its derived pages are neither hidden nor removed.
```

### FILL IN checklist
- None: every block was applied in this order and run against `fabca4b0f4`.

---

## Acceptance Criteria

- [ ] The page no longer says a forgotten page stays readable until the next drain, and states when a read shows nothing (spec AC8)
- [ ] It states that a caller of `forget_derived` must catch `RuntimeError` and retry (G5)
- [ ] `parrot sdd techwiki check --spec sdd/specs/dream-service-tech-debt.spec.md --root .` reports the page as present

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py -q`

---

## Test Specification

No new tests: documentation only. The commands above confirm the documented behaviour.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dream-service-tech-debt --feature-id FEAT-1026`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/dream-service-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/dream-service-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6410 dream-service-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6410
- Feature: dream-service-tech-debt
- Implementation SHA: 276f866846c1404a66e3ed204a1b6bc8a2d392eb
- Closed at (UTC): 2026-12-14T17:03:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 81s · Tokens: 517305 in / 1724 out |
