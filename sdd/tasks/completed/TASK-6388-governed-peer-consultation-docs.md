# TASK-6388: Documentation — wiki/mcp/roost/governed-peer-consultation.md

**Feature**: FEAT-1018 — agent policy detection that agrees with the policy engine
**Spec**: `sdd/specs/auth-agent-guard-tech-debt.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6387
**Assigned-to**: unassigned
**Discovered-from**: `issue:670172159d21`

---

## Context

The "PBAC rule" entry says public access requires that no loaded policy covers the agent, but not what
"covers" means. After TASK-6387 the answer is exact: whatever the policy engine applies to the agent
(spec §10).

---

## Scope

**Ladder**: R6 · reuses `wiki/mcp/roost/governed-peer-consultation.md:37` · est. 4 LOC

- Extend the `**PBAC rule**` entry with which policies protect an agent.

**NOT in scope**: any other section of the page, any code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/mcp/roost/governed-peer-consultation.md` | MODIFY | "PBAC rule" entry |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — documentation only.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/auth/agent_guard.py — behaviour to describe, after TASK-6387
def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool: ...
```

### Does NOT Exist
- ~~an option to choose which actions protect an agent~~ — every action does
- ~~a setting to turn the engine check off~~

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/mcp/roost/governed-peer-consultation.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/agent_guard.py#_has_agent_resource_policy"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep the entry one list item. Do not name private functions in the page.

---

## Implementation Blueprint

### Steps (in order)
1. Append the sentences below to the end of the existing item — *why*: the item already states the
   "no loaded policy covers the agent" rule they explain.

### `wiki/mcp/roost/governed-peer-consultation.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '- **PBAC rule**:' wiki/mcp/roost/governed-peer-consultation.md) -->
<!-- APPEND to the end of the line that starts with `- **PBAC rule**:` (verified: governed-peer-consultation.md:37) -->
 A policy covers the agent when the policy engine applies its resources to `agent:<name>`: exact names, every wildcard or bracket pattern the engine accepts, and a policy without resources, which covers every agent. Its actions do not matter: a policy limited to another action, such as `agent:configure`, also protects the agent, so a caller needs a policy that allows `agent:chat`.
```
**Why**: an operator who writes an `agent:configure` policy must know that it closes peer consultation.

### FILL IN checklist
- None.

---

## Acceptance Criteria

- [ ] The entry states the engine-based meaning of "covers", the policy without resources, and the any-action rule (spec AC7)
- [ ] `parrot sdd techwiki check --spec sdd/specs/auth-agent-guard-tech-debt.spec.md --root .` reports the page as present

---

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_agent_access_by_identity.py -q`

---

## Test Specification

No new tests: documentation only. The command above confirms the documented behaviour.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug auth-agent-guard-tech-debt --feature-id FEAT-1018`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/auth-agent-guard-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/auth-agent-guard-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6388 auth-agent-guard-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6388
- Feature: auth-agent-guard-tech-debt
- Implementation SHA: 0a23df403560efb3119fdd643baf363c20964c05
- Closed at (UTC): 2026-12-12T00:28:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 42.6s · Tokens: 176244 in / 1296 out |
