# TASK-6555: Teach /sdd-task to segment by high-impact symbol

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6550
**Assigned-to**: unassigned

---

## Context

Spec §2 "Planning (G3)" and §3 Module 5. Splitting by size does not lower blast, because blast belongs to the symbol. Covers AC10.

---

## Scope

**Ladder**: R6 · reuses `/sdd-task` §3 and §4b (`.claude/commands/sdd-task.md:118`) · est. 0 LOC

- Add the segmentation rule, the report step and the edited-symbol wording to the three `/sdd-task` variants.
- Update the `contract_symbols` wording in the task template.
- Regenerate the packaged copies.

**NOT in scope**: the wiki page (TASK-6556); the `sdd-worker` prompts (TASK-6554); existing task files.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-task.md` | MODIFY | Rule, report step, wording |
| `.agent/workflows/sdd-task.md` | MODIFY | Same |
| `.agents/skills/sdd-task/SKILL.md` | MODIFY | Same, condensed |
| `sdd/templates/task.md` | MODIFY | contract_symbols wording |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` | MODIFY | Regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` | MODIFY | Regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` | MODIFY | Regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` | MODIFY | Regenerated |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
None: this task edits prose only.

### Existing Signatures to Use
- `.claude/commands/sdd-task.md`: `**Task graph rules` in §3; `contract_symbols` bullet at 492; `### 4b. Validate the Task Graph` at 515; §6 output block.
- `.agent/workflows/sdd-task.md:488` and `.agents/skills/sdd-task/SKILL.md:161` — same `contract_symbols` bullet; SKILL step 10 is its graph check.
- `sdd/templates/task.md:86` — `contract_symbols MUST list every exact`.
- CLI: `parrot sdd task complexity <index> [--root .] [--max-strong 40] [--json]`.

### Does NOT Exist
- ~~a blocking strong-share check~~ — the report is advisory.
- ~~an `edited_symbols` field~~ — a symbol is edited when its file is a MODIFY target.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/commands/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/templates/task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- The `.claude` and `.agent` variants must stay equal: `test_command_twin_parity.py` checks them.
- Shipped text must not contain `packages/` or `scripts/` paths.
- Never edit `_assets` by hand.
- `.claude/` and `.agents/` can be read-only to a sandboxed seat. If an edit is denied, stop and report it: the host operator applies it.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the Claude command, then copy the same text to the agy workflow.
2. Condense it in the skill.
3. Update the template.
4. Run `python scripts/sdd/check_asset_sync.py --write`, then `--check`.

### `.claude/commands/sdd-task.md` and `.agent/workflows/sdd-task.md` (MODIFY)
```markdown
<!-- §3, BEFORE "**Task graph rules" -->
**Segment by high-impact symbol (FEAT-1040).** A task that edits a symbol with a blast radius of 30 or more goes to a
strong (expensive) seat. Put each such edit in its own minimal task, and put its consumers, tests and docs in separate
tasks that modify other files. Never split a task only to make it smaller: blast belongs to the symbol, so three tasks
that edit the same symbol are three strong tasks.
```
```markdown
<!-- REPLACE the contract_symbols bullet -->
- **`contract_symbols`**: The exact IDs of the existing symbols this task edits or references (e.g.,
  `"sym:<src>/<pkg>/module.py#ClassName.method"`). Include **every** existing symbol the task edits, at the narrowest
  qualname: the method, not its class. Only symbols in a `MODIFY` file count towards the blast radius.
```
```markdown
<!-- end of §4b -->
Then report the seat cost of the plan (advisory, exits 0):

```bash
parrot sdd task complexity sdd/tasks/index/<feature-slug>.json
```

Above 40% strong, revise the split around the high-impact symbols it lists, or state the reason in the §6 output.
Declare a missed symbol for each path it lists as undeclared. `unmeasured` tasks modify files an earlier task creates.
```
§6 output: add `Seats:      <S>/<M> strong (<P>%) — <reason when above 40%>` under the `Graph:` line. Keep the rest of the `contract_symbols` bullet (empty list rule).

### FILL IN checklist
- [ ] SKILL.md — the same three rules in its numbered-step style (steps 5, 6 and 10).
- [ ] template — "MUST list every existing symbol this task edits, at the narrowest qualname, and the ones it references"; keep the `[]` and `null` rules.

---

## Acceptance Criteria

- [ ] AC10 — the three variants and the template carry the segmentation rule and the edited-symbol wording.
- [ ] `python scripts/sdd/check_asset_sync.py --check` passes.
- [ ] The twin parity and ladder contract tests pass.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_command_twin_parity.py -q`
- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`
- `pytest tests/sdd/test_codex_sdd_sync.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation -q`

---

## Test Specification

No new test: the listed modules check parity, packaged copies and every documented command.

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6555
- Feature: sdd-complexity-blast-scope
- Implementation SHA: da62d36003fac337dfa6bd6dfda833a9eeb8d95b
- Closed at (UTC): 2026-12-17T00:51:22+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 526.5s · Tokens: 2576872/5342 |
