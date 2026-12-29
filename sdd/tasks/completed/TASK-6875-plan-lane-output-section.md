# TASK-6875: Plan lane — the report names the plan and its real next step

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-6874
**Assigned-to**: host session (/sdd-fix)
**Discovered-from**: `issue:9da0e7436cfa`

---

## Context

Step 12 and the `## Output` block of `/sdd-brief` always name `<slug>.brief.md` and a worker or manual next step. A
plan-lane run writes `<slug>.plan.md`, and an *Implement here* run is already implemented when it reports.

**Host-applied file.** `.claude/commands/sdd-brief.md` is protected, so it is not in the table below and a host
session commits it with the rest.

---

## Scope

**Ladder**: R7 · edits step 12 and the Output block of `/sdd-brief` · est. 10 LOC

- Step 12 reports the plan path for a plan-lane run.
- The Output block has a plan-lane variant: the plan path, the single task, and `/sdd-done <KEY>` as the only next
  step after *Implement here*.

**NOT in scope**: the regular lane's report (AC13); the Codex skill, which has no output section.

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
def _text() -> str: ...  # the whole command file
```

### Does NOT Exist

- an Output section in `.agents/skills/sdd-brief/SKILL.md`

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

Edit the two passages in both twins with the same text, then run `python scripts/sdd/check_asset_sync.py --write`.

### FILL IN checklist

- none

---

## Acceptance Criteria

- [ ] The report of a plan-lane run names `<slug>.plan.md`.
- [ ] After *Implement here* the only next step reported is `/sdd-done <KEY>`.
- [ ] `check_asset_sync.py --check` passes.

---

## Validation Commands` entry, then `parrot sdd lint check --worktree <wt> --base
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

`test_plan_lane_output_names_the_plan_and_the_real_next_step`.

---

## Agent Instructions

Apply from a host session in the feature worktree, commit, then close the task.

---

## Completion Note

**Completed by**: Claude (host session, /sdd-fix issue:9da0e7436cfa)
**Date**: 2026-12-29
**Notes**: Commit 2f260098aa. Both twins carry the same text and the packaged copies were regenerated. The feature's
whole Validation Contract and `check_asset_sync.py --check` passed. The new test fails on the previous text.

**Deviations from spec**: none
