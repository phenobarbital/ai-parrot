# TASK-6466: Documentation — sdd-coder-orchestrator guard section (codex verdict)

**Feature**: FEAT-1030 — Codex scope hook denies the guard's verdict action
**Spec**: `sdd/specs/tool-optimizations-hooks-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6465
**Assigned-to**: unassigned
**Discovered-from**: `issue:805da8dd182e`

---

## Context

Implements spec §3 Module 2 and §10. The "Guard (task tier only)" section says the guard **rewrites** a broad command
to the task-tier plan and names `_run_guarded_invocations`, which no longer exists. Since FEAT-709 the kernel answers
`verdict` with the verdict command, and after TASK-6465 the codex hook denies that action too.

---

## Scope

**Ladder**: R6 · reuses the existing section (`sdd-coder-orchestrator.md:623`) · est. 0 LOC

- Replace the paragraph that ends with `returning the scoped command the seat should run in its place.`

**NOT in scope**: the `guard_bash` peeling paragraph below it, any other section, any other page.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Guard section: `verdict`/`block` per host, codex denial |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py
VERDICT_ARGV: tuple[str, ...]  # line 21 — ("python", "scripts/sdd/select_tests.py", "--tier", "task", "--run", "--verdict")
class GuardOutcome:  # line 28 — action "allow" | "verdict" | "block"
# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py
async def _tool_run_command(...):  # line 1964 — MCP seats: guard_argv, then the verdict when action == "verdict" (line 1982)
# packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py
def evaluate_scope(command: str, cwd: Path) -> Optional[GuardDecision]:  # behaviour set by TASK-6465
```

### Does NOT Exist
- ~~`dispatchers/llm.py`'s `_run_guarded_invocations`~~ — gone; the MCP path is `_tool_run_command` (`llm.py:1964`).
- ~~a kernel `rewrite` action~~ — only `allow`, `verdict`, `block` since FEAT-709.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md", "action": "MODIFY"}
  ],
  "contract_symbols": ["sym:packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py#evaluate_scope"]
}
```

---

## Implementation Notes

- Read TASK-6465's merged code first: the page describes what it does, not what the spec hoped for.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the paragraph — *why*: it is the only place that tells a reader what each host does with the guard.
2. Run the techwiki check — *why*: it validates the page's structure and links.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
# occurrences: 1 each (verified: grep -cF)
# REPLACE from the line `similar), the guard either **rewrites** it to the task-tier plan (MCP seats via` (verified: :632)
# through `returning the scoped command the seat should run in its place.` (verified: :637) with:
similar), the guard replaces it with the task-tier **verdict** command (action `verdict`:
`python scripts/sdd/select_tests.py --tier task --run --verdict --worktree <worktree>`), which the MCP seats
(`dispatchers/llm.py`'s `_tool_run_command`) and the native Claude hook in `worktree_environment.py` run in its
place; when the plan is empty it **blocks** the command outright (action `block`). A codex seat cannot have its
command rewritten transparently, so `parrot_tools.tool_optimizations.hooks.py` (wired through `.codex/hooks.json` +
`scripts/sdd/codex_hook.sh`) **denies** both: a `verdict` denial quotes the verdict command the seat should run
instead, a `block` denial carries the block message (FEAT-1030).
```
**Why**: it names the action each host receives, so a future change to the kernel's actions has one place to update.

### FILL IN checklist
- None.

---

## Acceptance Criteria

- [ ] AC7 of the spec holds and the text matches the merged `hooks.py`.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/tool-optimizations-hooks-fixes.spec.md --root .`

---

## Test Specification

None: prose only.

---

## Agent Instructions

Follow `sdd/templates/task.md` § Agent Instructions.

---

## Completion Note



- Task: TASK-6466
- Feature: tool-optimizations-hooks-fixes
- Implementation SHA: 3cd3dce7850457b9da84d0e9b81f983858a7e8e6
- Closed at (UTC): 2026-12-15T01:06:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 46.1s · Tokens: 240665 in / 1380 out |
