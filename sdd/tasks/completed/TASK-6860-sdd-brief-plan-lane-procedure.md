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
   5. Fill in `## Completion Note`, run `parrot sdd task close HOTFIX-<KEY>-1 <slug> verified` from `<wt>`, and
      check that `git -C <wt> status --short` lists the plan and the index as staged. Commit
      `sdd: complete HOTFIX-<KEY>-1 — <title>` and push the branch.
   6. Skip step 12 and finish with `/sdd-done <KEY>`, which opens the PR; never open it here.

   When a **Demo** check, a validation command or lint is still red after one fix attempt, stop: leave the task
   `in-progress`, do not push, and report the failing command and its output.
```
**Why**: AC7, AC8, AC9 and AC16. Same edit in the twin (line 122).

### `.agents/skills/sdd-brief/SKILL.md` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). In the line that starts with `Codex invocation: ` (verified: `SKILL.md:16`).

```text
replace  [--research full|light] [--inline]`.
with     [--research full|light] [--inline] [--plan]`.
```
**Why**: AC5.

### `.agents/skills/sdd-brief/SKILL.md` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert above the line that starts with `- Never push to or merge into the `hotfix_base` branch` (verified: `SKILL.md:28`).

```markdown
- With `--plan`, write nothing outside the staging directory and provision no worktree before a human approves the plan. Refuse `--plan` with `--split`, with `--no-interview`, or when questions cannot be asked, before any ledger claim.
```
**Why**: the gate must survive hosts that read only the skill.

### `.agents/skills/sdd-brief/SKILL.md` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert above the line that starts with `8. **Stage the draft** under` (verified: `SKILL.md:39`).

```text
   - **Plan lane (`--plan`, step 7b of the full procedure)** replaces steps 8-12: stage `plan.md` from `sdd/templates/plan.md`, ask *Implement here* / *Launch worker* / *Revise* / *Cancel*, then write `sdd/briefs/<slug>.plan.md` with a one-task index and either implement it in this session, one commit per step with the plan kept true, or hand it to the worker of step 12 with one task file.
```
**Why**: keep the three leading spaces: it is a sub-item of step 7.

### `tests/sdd_scripts/test_sdd_brief_command_contract.py` (MODIFY)

Append at the end of the file (no anchor).

```python
def _plan_lane() -> str:
    """Return the plan-lane section (FEAT-1092)."""
    text = _text()
    return text[text.index("### 7b. Plan Lane") : text.index("### 8. Stage the Draft")]


def test_plan_lane_flag_and_refusals_precede_the_claim() -> None:
    """AC5/AC6: the flag is in the usage line; both refusals sit in step 1, before the ledger claim."""
    text = _text()
    assert "[--inline] [--plan]" in text
    parse = text[text.index("### 1. Parse Input") : text.index("### 2. Detect and Fetch the Source")]
    assert "`--plan --split`" in parse
    assert "`--plan --no-interview`, or questions cannot be asked" in parse
    assert text.index("### 1. Parse Input") < text.index("### 4. Claim a Ledger Source")


def test_plan_lane_gate() -> None:
    """AC7/AC8/AC16: nothing outside staging before the approval; four answers; the worker gets a task file."""
    lane = _plan_lane()
    assert "write nothing outside the git-ignored staging directory" in lane
    for token in (
        "*Implement here*", "*Launch worker*", "*Revise*", "*Cancel*", "release any ledger claim",
        "Do not offer it with `--inline`", "approved_at", "approved_by", "execution",
        "write one task file from\n     `sdd/templates/task.md`",
    ):
        assert token in lane, token


def test_plan_lane_inline_execution() -> None:
    """AC9: a commit per step with the plan kept true, validation, review profile, in-place close, no PR."""
    lane = _plan_lane()
    for token in (
        "fix(<slug>): HOTFIX-<KEY>-1 step <N>", "rewrite it in that same commit", "## Validation Commands",
        "review_profile: full", "parrot sdd task close HOTFIX-<KEY>-1 <slug> verified", "do not push",
        "never open it here",
    ):
        assert token in lane, token
    assert "parrot sdd launch worker" not in lane


def test_plan_lane_in_the_skill() -> None:
    """AC5: the Codex/agy skill names the flag and keeps the gate."""
    skill = (_DOC.parents[2] / ".agents/skills/sdd-brief/SKILL.md").read_text(encoding="utf-8")
    assert "[--inline] [--plan]" in skill
    assert "before a human approves the plan" in skill
```
**Why**: AC5 to AC9 and AC16.

### FILL IN checklist

- none: every block is complete

---

## Acceptance Criteria

- [ ] AC5: `--plan` is in the usage line of all three files.
- [ ] AC6: both refusals are in step 1.
- [ ] AC7, AC8: the gate, its four answers and the approval keys are stated.
- [ ] AC9: inline execution is stated as in spec §2.
- [ ] AC16: *Launch worker* writes one task file and points the index `file` at it.
- [ ] AC11: `check_asset_sync.py --check` passes.
- [ ] `ruff check` is clean on the changed Python files.
- [ ] No public symbol, file or dependency beyond the ones this task lists and the host-applied `.claude/commands/sdd-brief.md`.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_brief_command_contract.py -q`
- `pytest tests/sdd_scripts/test_sdd_brief_twin_contract.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py -q`

---

## Test Specification

The tests are the ones in the blueprint. Inside the worktree run them with
`PYTHONPATH=$PWD/packages/ai-parrot/src:$PWD`; without it the shared environment imports the main checkout.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug sdd-brief-plan-lane --feature-id FEAT-1092`.
2. Check that every `Depends-on` task is `done` in `sdd/tasks/index/sdd-brief-plan-lane.json`.
3. Re-run `grep -cF` for every anchor before editing; a count other than 1 means it moved: locate it again.
4. Stage only the files this task lists (a host session also stages `.claude/commands/sdd-brief.md`), commit, then close with `scripts/sdd/close_task.sh TASK-6860 sdd-brief-plan-lane verified` from the worktree.
5. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: Claude (host session, /sdd-start TASK-6860)
**Date**: 2026-12-29
**Notes**: Applied the blueprint to /sdd-brief (.claude one host-applied), the agy twin and the skill, regenerated
the three packaged copies, added the four plan-lane tests. Commit 68c9fbccb5. Validation: the four Validation
Commands, 61 passed; check_asset_sync.py --check passed; ruff clean; parrot sdd lint check 0 residual.
Checked: `parrot sdd task close` (step 7b.5.5) run from this worktree resolved the worktree, not the main
checkout (probed with a nonexistent task id), although spec §7 says it resolves the main checkout.

**Deviations from spec**: none
