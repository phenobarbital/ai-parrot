# TASK-5858: Documentation — wiki/flows/executors/docker-executor.md (per-dispatch execution-policy routing)

**Feature**: FEAT-933 — executors policy fixes
**Spec**: `sdd/specs/executors-policy-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5857
**Assigned-to**: unassigned
**Discovered-from**: `issue:3c281eae1bbd`

---

## Context

The spec's `docs.policy` is `required` with one page to update. The `## ExecutionPolicy` section of
`wiki/flows/executors/docker-executor.md` says "The policy is applied by `ToolManager` at registration; a tool
constructed with an explicit `executor=` is never overridden." After TASK-5857 that is no longer how routing works.

---

## Scope

Rewrite the paragraph that starts "Each rule instantiates its executor **once**" in the `## ExecutionPolicy` section so
it states:
- each rule still instantiates its executor once and every matching tool shares it;
- a `ToolManager` resolves the route **per dispatch** from its own policy (`ExecutionPolicy.route_for`), so a tool
  instance shared by several managers runs where the dispatching manager's policy says, and runs in-process when that
  policy has no matching rule;
- registration still applies the policy, but only as the fallback for a direct `tool.execute()` call outside any
  `ToolManager` dispatch (`apply_to_tool` stores it privately; `tool.executor` stays the constructor value);
- a tool or toolkit constructed with an explicit `executor=` is never overridden;
- `ToolManager.clone()` (per-user sessions, FEAT-593 toolkit overrides) shares the bot's policy; only the bot's own
  manager closes the executors on `cleanup()` (live instances you passed in stay yours to close);
- the policy never routes a tenant-bound tool: the matched rule is skipped (warning at registration) and the tool runs
  in-process, because its tool scope lives in this process only.

**NOT in scope**: other sections of the page, other pages, code.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `wiki/flows/executors/docker-executor.md` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

Verified against `origin/dev` `02dd67b62a`.

### Verified Imports
None (documentation only).

### Existing Signatures to Use
```python
# Names the page may cite — they exist after TASK-5857:
ExecutionPolicy.route_for(tool) -> Optional[ToolExecutionRoute]  # packages/ai-parrot/src/parrot/tools/executors/policy.py
ExecutionPolicy.apply_to_tool(tool) -> bool                       # same file; stores the direct-call fallback
ToolManager.clone(*, include_search_tool=False) -> ToolManager    # packages/ai-parrot/src/parrot/tools/manager.py
ToolManager.close_executors() -> None                             # same file; owner only
```

### Does NOT Exist
- ~~`ExecutionPolicy.resolve_for_dispatch()`~~, ~~`current_tool_execution_route()`~~ — do not cite
- `AbstractTool._policy_route` / `_execution_route()` are private — describe the behavior, do not document them as API

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/flows/executors/docker-executor.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the page's voice: short paragraphs, backticked names, no headings added.
- The page has no frontmatter; do not add one.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the paragraph below the registry-names paragraph in `## ExecutionPolicy` — *why*: it is the only statement the
   feature made false.
2. Run `parrot sdd techwiki check --spec sdd/specs/executors-policy-fixes.spec.md --root .` and the Validation Command — *why*:
   the docs gate and the code it describes must both pass.

### `wiki/flows/executors/docker-executor.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'rule shares it (one warm container, not N). The policy is applied by' docker-executor.md) -->
<!-- REPLACE the paragraph starting `Each rule instantiates its executor **once**` (5 lines, ends `close).`) with: -->
Each rule instantiates its executor **once** — every tool matching the
rule shares it (one warm container, not N). A `ToolManager` resolves the
route **per dispatch** from its own policy (`ExecutionPolicy.route_for`),
so a tool instance shared by several managers runs where the dispatching
manager's policy says, and in-process when that policy has no matching
rule. <!-- FILL IN: registration fallback for direct execute(); explicit executor= wins; clone() shares the policy and
only the bot's manager closes executors on cleanup(); tenant-bound tools are never routed (warning at registration) -->
```
**Why**: the page must describe the shipped routing model; everything else in the section (precedence, spec syntax,
registry names) is unchanged.

### FILL IN checklist
- [ ] the remaining sentences of the paragraph — bounded by this task's Scope bullets

---

## Acceptance Criteria

- [ ] The page no longer says the policy is applied at registration as the routing mechanism.
- [ ] It covers per-dispatch routing, the direct-call fallback, explicit `executor=`, `clone()` sharing + owner-only close,
      and the tenant-bound skip.
- [ ] `parrot sdd techwiki check --spec sdd/specs/executors-policy-fixes.spec.md --root .` prints `Docs: required — ok`.

---

## Validation Commands

- `pytest tests/tools/executors/test_execution_policy.py -q`

---

## Test Specification

No new tests: the Validation Command re-runs the policy tests (updated by TASK-5857) for the behavior this page describes;
the techwiki check is the docs gate (Acceptance Criteria).

---

## Agent Instructions

1. Work in the FEAT-933 worktree only, after TASK-5857 is `done`.
2. Edit only the paragraph named in the Scope.
3. Run the techwiki check and the Validation Command.
4. Commit: `docs(executors-policy-fixes): TASK-5858 — per-dispatch execution-policy routing`.
5. Close with `scripts/sdd/close_task.sh TASK-5858 executors-policy-fixes verified`, fill in the Completion Note, commit the
   SDD state.

---

## Completion Note

**Completed by**: agent:sdd-fix:fda49a91 (Claude Code, Opus 5.5, `/sdd-fix issue:3c281eae1bbd`)
**Date**: 2026-12-02
**Implementing commit**: `964b803c5b` on `feat-FEAT-933-executors-policy-fixes`

**Notes**: Replaced the single paragraph starting "Each rule instantiates its executor **once**" in the
`## ExecutionPolicy` section of `wiki/flows/executors/docker-executor.md`. It now covers, in order: one executor per
rule; per-dispatch routing via `ExecutionPolicy.route_for` (in-process when the dispatching manager's policy has no
matching rule); registration (`apply_to_tool`) as the private direct-call fallback with `tool.executor` keeping the
constructor value; explicit `executor=` never overridden; `ToolManager.clone()` sharing the policy with only the bot's
manager closing executors on `cleanup()`; the tenant-bound skip (warning at registration). Private names
(`_policy_route`, `_execution_route()`) are described, not cited. No other section or page touched.

**Validation**: `parrot sdd techwiki check --spec sdd/specs/executors-policy-fixes.spec.md --root .` → `Docs: required — ok`;
`pytest tests/tools/executors/test_execution_policy.py -q` → 20 passed (worktree, `PYTHONPATH=packages/ai-parrot/src`).

**Deviations from spec**: none
