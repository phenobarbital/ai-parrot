# TASK-6874: Plan lane — inline runs commit the plan and revalidate review fixes

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6860, TASK-6861
**Assigned-to**: host session (/sdd-fix)
**Discovered-from**: `issue:87aeb88e84a5`
**Discovered-from**: `issue:6be6d81777fc`

---

## Context

The feature review found AC9 unmet. Step 7b.3 of `/sdd-brief --plan` reuses the `git add` of step 11, which names
`sdd/briefs/<slug>/tasks/`. An inline run never creates that directory, so `git add` exits 128 and stages nothing,
and the block still pushes. Step 7b.5 also lets code-review fixes be pushed uncommitted or unvalidated, and asks to
commit what `parrot sdd lint apply` already commits.

**Host-applied file.** `.claude/commands/sdd-brief.md` is protected, so it is not in the table below and a host
session commits it with the rest.

---

## Scope

**Ladder**: R7 · edits step 7b of `/sdd-brief` · est. 25 LOC

- State which paths step 11 stages per execution mode, and stop without pushing when `git add` or `git commit` fails.
- Commit review fixes, rerun validation and lint, and stop on an unanswered escalation.
- Drop the redundant lint commit.

**NOT in scope**: the shell block of step 11 (the regular lane is unchanged, AC13); the Output section
(`issue:9da0e7436cfa`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agent/workflows/sdd-brief.md` | MODIFY | same text as the host-applied `.claude/commands/sdd-brief.md` |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | packaged copy |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | packaged copy |
| `tests/sdd_scripts/test_sdd_brief_command_contract.py` | MODIFY | regression test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# none beyond the ones the test module already has (Path)
```

### Existing Signatures to Use

```python
# tests/sdd_scripts/test_sdd_brief_command_contract.py
def _plan_lane() -> str: ...  # the text of step 7b
```

### Does NOT Exist

- a separate git block for the plan lane: it reuses step 11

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
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md",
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

Apply this patch, then run `python scripts/sdd/check_asset_sync.py --write`.

````diff
diff --git a/.agent/workflows/sdd-brief.md b/.agent/workflows/sdd-brief.md
index eccab5f..122ff86 100644
--- a/.agent/workflows/sdd-brief.md
+++ b/.agent/workflows/sdd-brief.md
@@ -150,6 +150,9 @@ no worktree.
    - The index has exactly one task, `HOTFIX-<KEY>-1`. For *Implement here* its `file` is the plan itself and
      nothing is written under `sdd/briefs/<slug>/tasks/`. For *Launch worker* write one task file from
      `sdd/templates/task.md` as step 10 does and point `file` at it: the coder engine cannot read a plan.
+   - Step 11 stages `sdd/briefs/<slug>.plan.md`, `sdd/briefs/<slug>.index.json` and the Jira intent, plus
+     `sdd/briefs/<slug>/tasks/` only for *Launch worker*: `git add` refuses a missing path and then stages
+     nothing. When `git add` or `git commit` fails, stop and do not push.
    - The commit message is `sdd: add plan for <KEY> — <slug>`.
 4. ***Launch worker***: continue at step 12, unchanged.
 5. ***Implement here***, inside `<wt>`:
@@ -160,12 +163,15 @@ no worktree.
       plan lists; a new file is a departure and is added to its table first.
    3. Run every `## Validation Commands` entry, then `parrot sdd lint check --worktree <wt> --base
       origin/<base_branch> --path <file>` (repeat `--path` per listed file) and `parrot sdd lint apply` with the
-      same arguments. Commit what lint changed and rerun the validation commands.
+      same arguments. `lint apply` commits its own edits: read its report and exit code, then rerun the
+      validation commands.
    4. When the index header says `review_profile: full`, run one `code-reviewer` subagent with a neutral brief: the
       diff, the plan's requirements and the question whether the diff satisfies them, never your own assessment.
       Mark each finding CONFIRM (fix it), REJECT (with the reason) or ESCALATE (ask the owner). `light` skips this.
+      Commit the fixes and run step 3 again. Do not go on while an escalated finding is unanswered.
    5. Fill in `## Completion Note`, run `parrot sdd task close HOTFIX-<KEY>-1 <slug> verified` from `<wt>`, and
-      check that `git -C <wt> status --short` lists the plan and the index as staged. Commit
+      check that `git -C <wt> status --short` lists the plan and the index as staged and no other tracked change.
+      Commit
       `sdd: complete HOTFIX-<KEY>-1 — <title>` and push the branch.
    6. Skip step 12 and finish with `/sdd-done <KEY>`, which opens the PR; never open it here.
 
diff --git a/.claude/commands/sdd-brief.md b/.claude/commands/sdd-brief.md
index cae9cc9..e4e17d0 100644
--- a/.claude/commands/sdd-brief.md
+++ b/.claude/commands/sdd-brief.md
@@ -146,6 +146,9 @@ no worktree.
    - The index has exactly one task, `HOTFIX-<KEY>-1`. For *Implement here* its `file` is the plan itself and
      nothing is written under `sdd/briefs/<slug>/tasks/`. For *Launch worker* write one task file from
      `sdd/templates/task.md` as step 10 does and point `file` at it: the coder engine cannot read a plan.
+   - Step 11 stages `sdd/briefs/<slug>.plan.md`, `sdd/briefs/<slug>.index.json` and the Jira intent, plus
+     `sdd/briefs/<slug>/tasks/` only for *Launch worker*: `git add` refuses a missing path and then stages
+     nothing. When `git add` or `git commit` fails, stop and do not push.
    - The commit message is `sdd: add plan for <KEY> — <slug>`.
 4. ***Launch worker***: continue at step 12, unchanged.
 5. ***Implement here***, inside `<wt>`:
@@ -156,12 +159,15 @@ no worktree.
       plan lists; a new file is a departure and is added to its table first.
    3. Run every `## Validation Commands` entry, then `parrot sdd lint check --worktree <wt> --base
       origin/<base_branch> --path <file>` (repeat `--path` per listed file) and `parrot sdd lint apply` with the
-      same arguments. Commit what lint changed and rerun the validation commands.
+      same arguments. `lint apply` commits its own edits: read its report and exit code, then rerun the
+      validation commands.
    4. When the index header says `review_profile: full`, run one `code-reviewer` subagent with a neutral brief: the
       diff, the plan's requirements and the question whether the diff satisfies them, never your own assessment.
       Mark each finding CONFIRM (fix it), REJECT (with the reason) or ESCALATE (ask the owner). `light` skips this.
+      Commit the fixes and run step 3 again. Do not go on while an escalated finding is unanswered.
    5. Fill in `## Completion Note`, run `parrot sdd task close HOTFIX-<KEY>-1 <slug> verified` from `<wt>`, and
-      check that `git -C <wt> status --short` lists the plan and the index as staged. Commit
+      check that `git -C <wt> status --short` lists the plan and the index as staged and no other tracked change.
+      Commit
       `sdd: complete HOTFIX-<KEY>-1 — <title>` and push the branch.
    6. Skip step 12 and finish with `/sdd-done <KEY>`, which opens the PR; never open it here.
 
diff --git a/tests/sdd_scripts/test_sdd_brief_command_contract.py b/tests/sdd_scripts/test_sdd_brief_command_contract.py
index 6bbbfa0..d93edad 100644
--- a/tests/sdd_scripts/test_sdd_brief_command_contract.py
+++ b/tests/sdd_scripts/test_sdd_brief_command_contract.py
@@ -119,3 +119,12 @@ def test_plan_lane_is_documented() -> None:
         if line.startswith("| `/sdd-brief <source>` |")
     )
     assert "--plan" in row
+
+
+def test_plan_lane_stages_only_existing_paths_and_revalidates_review_fixes() -> None:
+    """AC9: an inline run has no tasks/ directory to stage, and review fixes are validated before the push."""
+    lane = _plan_lane()
+    assert "`sdd/briefs/<slug>/tasks/` only for *Launch worker*" in lane
+    assert "stop and do not push" in lane
+    assert "Commit the fixes and run step 3 again" in lane
+    assert "Commit what lint changed" not in lane
````

### FILL IN checklist

- none: the patch is complete

---

## Acceptance Criteria

- [ ] An inline plan run is told not to stage `sdd/briefs/<slug>/tasks/`, and not to push after a failed add or commit.
- [ ] Review fixes are committed and revalidated before the close.
- [ ] `check_asset_sync.py --check` passes.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_brief_command_contract.py -q`
- `pytest tests/sdd_scripts/test_sdd_brief_twin_contract.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

`test_plan_lane_stages_only_existing_paths_and_revalidates_review_fixes`, in the patch above.

---

## Agent Instructions

Apply from a host session in the feature worktree, commit, then close the task.

---

## Completion Note

**Completed by**: Claude (host session, /sdd-fix issue:87aeb88e84a5)
**Date**: 2026-12-29
**Notes**: Applied the patch the worker prepared and regenerated the two packaged copies. Commit 59a19d4514. The
feature's whole Validation Contract passed (264 tests) and `check_asset_sync.py --check` passed. The new test fails on
the previous text of the command.

**Deviations from spec**: none
