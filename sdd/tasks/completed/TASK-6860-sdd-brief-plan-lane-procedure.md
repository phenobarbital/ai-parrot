# TASK-6860: /sdd-brief --plan procedure

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6855, TASK-6856, TASK-6858
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 4: the flag, its refusals, the approval gate, the one-task materialization, and inline execution.

**Host-applied file.** `.claude/commands/sdd-brief.md` is protected (`packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:12`), so it is
not in the table below: a host session edits and commits it on the feature branch first, with the blueprint block
marked for that path. The other files must match it, so the simplest route is to do the whole task from that same
host session (`/sdd-start TASK-6860`). Verification of the host edit: this task's Validation Commands.

---

## Scope

**Ladder**: R7 · reuses steps 1-12 of `/sdd-brief` (`.claude/commands/sdd-brief.md:112`) · est. 90 LOC

- Add `--plan` to the usage line and to step 1, with the refusals.
- Add `### 7b. Plan Lane` between steps 7 and 8.
- Mirror it in the agy twin and summarize it in the skill.
- Regenerate the three packaged copies and add the tests.

**NOT in scope**: steps 8-12 themselves; the `sdd-worker` agent; size or severity limits (decided: none).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agent/workflows/sdd-brief.md` | MODIFY | same text |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | usage, guardrail, step summary |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | packaged copy |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | packaged copy |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | packaged copy |
| `tests/sdd_scripts/test_sdd_brief_command_contract.py` | MODIFY | plan-lane tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# none beyond the ones the test module already has (Path)
```

### Existing Signatures to Use

```python
# tests/sdd_scripts/test_sdd_brief_command_contract.py
_DOC = <repo>/.claude/commands/sdd-brief.md   # line 7
def _text() -> str: ...                       # line 10
# tests/sdd_scripts/test_sdd_brief_twin_contract.py:47
#   the agy twin must equal the Claude body except for the launch commands and the fallback rule
```

### Does NOT Exist

- `/sdd-plan`: no such command
- `parrot sdd brief write-plan`: the `brief` noun has only `plan` (a worktree plan) and `write-index`
- a second copy of `parrot sdd launch worker`: the section refers to step 12 instead

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_sdd_brief_command_contract.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

The code below was applied to a baseline of `dev` at 78b7cd9769 and its tests passed there. Apply it as written unless an anchor has moved.

### Steps (in order)

1. Apply the usage, step 1 and step 7b blocks to `.claude/commands/sdd-brief.md`, then the same three to `.agent/workflows/sdd-brief.md` (anchors at lines 14, 36 and 122). *Why*: the twin test compares them.
2. Do not write the launch command, `git worktree add` or the id-reservation script name in the new text. *Why*: existing contract tests forbid them there.
3. Apply the three skill blocks.
4. Run `python scripts/sdd/check_asset_sync.py --write`, then `--check`, and commit the `_assets/` copies this task lists. *Why*: `test_repo_assets_in_sync` compares the real tree, so a stale copy turns this task red.
5. Append the tests.

### `.claude/commands/sdd-brief.md` (host-applied)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Replace `/sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full|light] [--inline]` (verified: `sdd-brief.md:10`).

```text
/sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full|light] [--inline] [--plan]
```
**Why**: AC5. Same edit in `.agent/workflows/sdd-brief.md:14`.

### `.claude/commands/sdd-brief.md` (host-applied)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert below the line that ends with ``--inline` keeps the pre-FEAT-965 hand-off: step 12 launches nothing.` (verified: `sdd-brief.md:32`).

```markdown
`--plan` selects the plan lane (step 7b): one approved plan instead of a brief plus task files. Refuse these
combinations here, before any ledger claim:

- `--plan --split`: `⚠️  A plan is one task; use /sdd-brief <source> --split for several.`
- `--plan --no-interview`, or questions cannot be asked:
  `⚠️  --plan needs a human approval; use /sdd-brief <source> without --plan.`
```
**Why**: AC6: refused before the ledger claim of step 4. Leave one blank line on each side. Same edit in the twin (line 36).

### `.claude/commands/sdd-brief.md` (host-applied)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert above, with one blank line between, `### 8. Stage the Draft` (verified: `sdd-brief.md:118`).

```markdown
### 7b. Plan Lane (`--plan`)

Only with `--plan`; otherwise continue at step 8. This lane has no size or severity limit: whoever passes the flag
owns that call. Until the approval below, write nothing outside the git-ignored staging directory and provision
no worktree.

1. **Stage the plan.** Render `sdd/templates/plan.md` to `sdd/state/.brief/<slug>-<RUN_ID>/plan.md` (this replaces
   step 8). Number the requirements; each step cites the ones it serves and ends with a **Demo:** line naming an
   observable check. Someone who has not seen this conversation must be able to implement the change from the plan
   alone. Print the whole plan.
2. **Ask for approval**, one question with these answers:
   - *Implement here* — this session implements the plan.
   - *Launch worker* — a detached `sdd-worker` implements it. Do not offer it with `--inline`.
   - *Revise* — apply the correction to the staged plan, print it and ask again, as often as needed.
   - *Cancel* — release any ledger claim as step 4 requires, leave the staged plan for inspection and stop.
3. **Materialize the approved plan** with steps 9-11 and these differences:
   - The document is `<wt>/sdd/briefs/<slug>.plan.md`, not `<slug>.brief.md`. Use that path in `write-index`, in
     `parrot sdd jira prepare` and in `git add`. The `ledger_issue`, `ledger_issues` and `claim_actor` rules of
     step 10 apply unchanged.
   - Set `approved_at` (UTC ISO-8601), `approved_by` (`git config user.name`) and `execution` (`inline` or
     `worker`) in its frontmatter.
   - The index has exactly one task, `HOTFIX-<KEY>-1`. For *Implement here* its `file` is the plan itself and
     nothing is written under `sdd/briefs/<slug>/tasks/`. For *Launch worker* write one task file from
     `sdd/templates/task.md` as step 10 does and point `file` at it: the coder engine cannot read a plan.
   - The commit message is `sdd: add plan for <KEY> — <slug>`.
4. ***Launch worker***: continue at step 12, unchanged.
5. ***Implement here***, inside `<wt>`:
   1. Set the task's `status` to `in-progress` and its `started_at` in the index; commit only the index.
   2. For each step in order: implement it, run its **Demo** check, tick its checkbox, and commit the code and the
      plan together as `fix(<slug>): HOTFIX-<KEY>-1 step <N> — <title>`. When a step cannot be done as planned,
      rewrite it in that same commit and add one line under `## Decisions` saying why. Stage only the files the
      plan lists; a new file is a departure and is added to its table first.
   3. Run every `## Validation Commands` entry, then `parrot sdd lint check --worktree <wt> --base
      origin/<base_branch> --path <file>` (repeat `--path` per listed file) and `parrot sdd lint apply` with the
      same arguments. Commit what lint changed and rerun the validation commands.
   4. When the index header says `review_profile: full`, run one `code-reviewer` subagent with a neutral brief: the
      diff, the plan's requirements and the question whether the diff satisfies them, never your own assessment.
      Mark each finding CONFIRM (fix it), REJECT (with the reason) or ESCALATE (ask the owner). `light` skips this.
   5. Fill in `## Completion Note

**Completed by**: Claude (host session, /sdd-start TASK-6860)
**Date**: 2026-12-29
**Notes**: Applied the blueprint to /sdd-brief (.claude one host-applied), the agy twin and the skill, regenerated
the three packaged copies, added the four plan-lane tests. Commit 68c9fbccb5. Validation: the four Validation
Commands, 61 passed; check_asset_sync.py --check passed; ruff clean; parrot sdd lint check 0 residual.
Checked: `parrot sdd task close` (step 7b.5.5) run from this worktree resolved the worktree, not the main
checkout (probed with a nonexistent task id), although spec §7 says it resolves the main checkout.

**Deviations from spec**: none
