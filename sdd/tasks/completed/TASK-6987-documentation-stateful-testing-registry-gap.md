# TASK-6987: Documentation — wiki/bots/testing/stateful-testing.md

**Feature**: FEAT-1105 — AgentRegistry.unregister clears roost and policy state
**Spec**: `sdd/specs/registry-registry-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:6f13e42a0e90`

---

## Context

`wiki/bots/testing/stateful-testing.md` documents, under "Known production gaps are pinned, not
hidden", that two registry tests are strict xfails citing `issue:6f13e42a0e90`. FEAT-1105 fixes
that issue (TASK-6986 makes `AgentRegistry.unregister` drop the agent's roost capability entries
and policy state, and removes the xfail markers). The page must say what is true after the fix.
Implements spec §10.

---

## Scope

**Ladder**: R6 · reuses `CapabilityRegistry.unregister_agent` (verified: `packages/ai-parrot/src/parrot/registry/capabilities/registry.py:257`) · est. 6 LOC

- Rewrite the "Registry" sub-bullet (lines 193-198) of `wiki/bots/testing/stateful-testing.md`.

**NOT in scope**: any code or test file (TASK-6986); any other paragraph of the page; the
ToolManager sub-bullet directly above it.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/testing/stateful-testing.md` | MODIFY | Replace the registry sub-bullet |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — documentation only.

### Existing Signatures to Use
```text
# wiki/bots/testing/stateful-testing.md:193-198 (current text, to be replaced)
  - Registry: two directed tests, `test_unregister_removes_roost_entry` and
    `test_unregister_clears_policy_failure`, are strict xfails. Each raises only its own private
    exception (`_StaleRoostEntry` or `_StalePolicyFailure`) and cites `issue:6f13e42a0e90`.
    Fixture errors and ordinary assertions still fail. Fixing either leak produces a strict XPASS,
    which fails the run until the marker is removed. The registry machine does not model roost or
    policy state. It checks only the listing, `has()` and factory identity.
```
The tests live in `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py`.

### Does NOT Exist
- ~~A separate registry testing page~~ — the only page is `wiki/bots/testing/stateful-testing.md`
- ~~An xfail on the ToolManager invariant~~ — that gap is an invariant, not an xfail; leave its bullet alone

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/bots/testing/stateful-testing.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the two-space-indented sub-bullet form and the 100-column wrap of the surrounding text.
- Do not change the page front matter (`title`, `summary`).

---

## Implementation Blueprint

### Steps (in order)
1. Replace lines 193-198 with the block below — *why*: the paragraph describes xfail markers that FEAT-1105 removes.
2. Run the Validation Command — *why*: it checks the page the spec declares.

### `wiki/bots/testing/stateful-testing.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'Registry: two directed tests' wiki/bots/testing/stateful-testing.md) -->
<!-- REPLACE the six lines starting at `  - Registry: two directed tests, ` (verified: stateful-testing.md:193) with: -->
  - Registry: two directed tests, `test_unregister_removes_roost_entry` and
    `test_unregister_clears_policy_failure`, are regression tests for `issue:6f13e42a0e90`
    (fixed in FEAT-1105): `AgentRegistry.unregister` now drops the removed agent's roost
    capability entries, policy-source failures and pending DB permissions. They were strict
    xfails while the leak existed. The registry machine does not model roost or policy state.
    It checks only the listing, `has()` and factory identity.
```
Do not copy the two `<!-- ... -->` comment lines into the page.

**Why**: the heading bullet says known gaps are pinned; this one is closed, so the text records
what the tests now guard instead of describing a marker that no longer exists.

### FILL IN checklist
- [ ] None — the replacement text is fixed.

---

## Acceptance Criteria

Covers: AC6

- [ ] The registry sub-bullet no longer says the tests are strict xfails that are still active
- [ ] It names `issue:6f13e42a0e90` and FEAT-1105
- [ ] No other line of the page changed

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/registry-registry-fixes.spec.md --root .`

---

## Test Specification

No test code. The validation command checks the declared page.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug registry-registry-fixes --feature-id FEAT-1105`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm the six quoted lines are still at 193-198
5. **Update status** in `sdd/tasks/index/registry-registry-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint block
7. **Verify** all acceptance criteria are met — run the Validation Command
8. **Commit** — stage only `wiki/bots/testing/stateful-testing.md`
9. **Close the task** with `parrot sdd task close TASK-6987 registry-registry-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6987
- Feature: registry-registry-fixes
- Implementation SHA: ddd9785eee05307c739a598cfd3bedd9b2783320
- Closed at (UTC): 2027-01-01T01:52:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 39s · Tokens: 70354 total |
