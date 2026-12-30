# TASK-6895: Align brief staging and worktree guidance

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6890, TASK-6892
**Assigned-to**: unassigned

## Context

The brief commands and worktree guides need the same lifetime and cleanup rules as the Python writers.

**Host session required.** The command sources `.claude/commands/sdd-brief.md` are protected by `parrot/flows/dev_loop/protected_paths.py`. Run this task from the host on the feature branch. Apply and commit those blueprint edits there first. A worker verifies those edits and never writes those paths. Record the host commit and verification in completion evidence.

## Scope

**Ladder**: R6 · reuses existing command text and the primary-checkout idiom · est. ~0 LOC

- Update brief staging on all three hosts to keep drafts available across checkout removal.

**NOT in scope** — Changes beyond the table and the host-applied sources above, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agent/workflows/sdd-brief.md` | MODIFY | Move draft staging and handoff to shared .brief |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | Move draft staging and handoff to shared .brief |
| `sdd/WORKFLOW.md` | MODIFY | Correct research, resume and cleanup guidance |
| `docs/sdd/WORKFLOW.md` | MODIFY | Correct research, resume and cleanup guidance |
| `docs/sdd/CODEX.md` | MODIFY | Correct research, resume and cleanup guidance |
| `.claude/rules/worktree-management.md` | MODIFY | Describe the validated shared grant and local scratch |
| `.agent/skills/worktree-management/SKILL.md` | MODIFY | Describe the validated shared grant and local scratch |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

Use the exact text anchors and line numbers below. No Python API changes.

### Does NOT Exist

- CLAUDE.md has no matching state citation. The agent worktree skill is a separate twin outside the generated map.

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
      "path": "sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "docs/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "docs/sdd/CODEX.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/rules/worktree-management.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/skills/worktree-management/SKILL.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

TASK-6890 provides the validated native and prefix grants. TASK-6892 enforces the documented shared intake boundary.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Update brief staging on all three hosts to keep drafts available across checkout removal.
2. Describe the actual writable boundary in both rules and all workflow guides to prevent fallback to a broader parent.
3. Review the eight tracked sources for stale staging or cleanup instructions and confirm the two sandbox boundary regressions.

### `.claude/commands/sdd-brief.md` (host-applied)

```text
# .claude/commands/sdd-brief.md:131 · occurrences: 1 (grep -Fc)
# Anchor: 1. **Stage the plan.** Render `sdd/templates/plan.md` to `sdd/state/.brief/<slug>-<RUN_ID>/plan.md` (this replaces
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

# Resolve $RESEARCH/.brief/<slug>-<RUN_ID>/plan.md and sibling resumable files.
# Keep inline and split modes, operator cleanup and existing tracked task destinations.
# Never add private plans or inputs to commit lists, logs or CI artifacts.
```

**Why** — Brief work can be resumed from another worktree. Losing disposable input must not affect handoff.

### `.agent/workflows/sdd-brief.md` (MODIFY)

```text
# .agent/workflows/sdd-brief.md:135 · occurrences: 1 (grep -Fc)
# Anchor: 1. **Stage the plan.** Render `sdd/templates/plan.md` to `sdd/state/.brief/<slug>-<RUN_ID>/plan.md` (this replaces
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

# Resolve $RESEARCH/.brief/<slug>-<RUN_ID>/plan.md and sibling resumable files.
# Keep inline and split modes, operator cleanup and existing tracked task destinations.
# Never add private plans or inputs to commit lists, logs or CI artifacts.
```

**Why** — Brief work can be resumed from another worktree. Losing disposable input must not affect handoff.

### `.agents/skills/sdd-brief/SKILL.md` (MODIFY)

```text
# .agents/skills/sdd-brief/SKILL.md:41 · occurrences: 1 (grep -Fc)
# Anchor: 8. **Stage the draft** under `sdd/state/.brief/<slug>-<RUN_ID>/` (git-ignored).
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

# Resolve $RESEARCH/.brief/<slug>-<RUN_ID>/plan.md and sibling resumable files.
# Keep inline and split modes, operator cleanup and existing tracked task destinations.
# Never add private plans or inputs to commit lists, logs or CI artifacts.
```

**Why** — Brief work can be resumed from another worktree. Losing disposable input must not affect handoff.

### `sdd/WORKFLOW.md` (MODIFY)

```text
# sdd/WORKFLOW.md:30 · occurrences: 1 (grep -Fc)
# Anchor: writes `sdd/proposals/<feature>.proposal.md` (research state under `sdd/state/<FEAT-ID>/`).
Shared evidence lives under the primary checkout’s .parrot/research/<FEAT-ID>/.
Intake, design research, briefs and unscoped expert runs use private run directories.
# FILL IN: AC5 and AC18 update the artifact tables, examples and any pruning text.
# Only stale intake children are pruned. Operators clean disposable local scratch.
```

**Why** — A reader must be able to find resumable evidence without adding it to a public commit.

### `docs/sdd/WORKFLOW.md` (MODIFY)

```text
# docs/sdd/WORKFLOW.md:25 · occurrences: 1 (grep -Fc)
# Anchor: | `sdd/state/<FEAT-ID>/` | Research / design-research artifacts of a feature |
Shared evidence lives under the primary checkout’s .parrot/research/<FEAT-ID>/.
Intake, design research, briefs and unscoped expert runs use private run directories.
# FILL IN: AC5 and AC18 update the artifact tables, examples and any pruning text.
# Only stale intake children are pruned. Operators clean disposable local scratch.
```

**Why** — A reader must be able to find resumable evidence without adding it to a public commit.

### `docs/sdd/CODEX.md` (MODIFY)

```text
# docs/sdd/CODEX.md:175 · occurrences: 1 (grep -Fc)
# Anchor: 3. Persists findings under `sdd/state/<FEAT-ID>/`.
Shared evidence lives under the primary checkout’s .parrot/research/<FEAT-ID>/.
Intake, design research, briefs and unscoped expert runs use private run directories.
# FILL IN: AC5 and AC18 update the artifact tables, examples and any pruning text.
# Only stale intake children are pruned. Operators clean disposable local scratch.
```

**Why** — A reader must be able to find resumable evidence without adding it to a public commit.

### `.claude/rules/worktree-management.md` (MODIFY)

```text
# .claude/rules/worktree-management.md:55 · occurrences: 1 (grep -Fc)
# Anchor: the primary checkout's `.parrot/experience/` directory
The validated primary .parrot/research/ directory is writable from a linked checkout.
Disposable scratch belongs to the current checkout. Existing primary artifacts permissions stay unchanged.
```

**Why** — Sandbox instructions must match the effective filesystem policy.

### `.agent/skills/worktree-management/SKILL.md` (MODIFY)

```text
# .agent/skills/worktree-management/SKILL.md:52 · occurrences: 1 (grep -Fc)
# Anchor: Sandboxed sessions never load
The validated primary .parrot/research/ directory is writable from a linked checkout.
Disposable scratch belongs to the current checkout. Existing primary artifacts permissions stay unchanged.
```

**Why** — Sandbox instructions must match the effective filesystem policy.

### FILL IN checklist

- [ ] `sdd-brief.md` — Move draft staging and handoff to shared .brief. Check AC5, AC18 as applicable.
- [ ] `sdd-brief.md` — Move draft staging and handoff to shared .brief. Check AC5, AC18 as applicable.
- [ ] `SKILL.md` — Move draft staging and handoff to shared .brief. Check AC5, AC18 as applicable.
- [ ] `WORKFLOW.md` — Correct research, resume and cleanup guidance. Check AC5, AC18 as applicable.
- [ ] `WORKFLOW.md` — Correct research, resume and cleanup guidance. Check AC5, AC18 as applicable.
- [ ] `CODEX.md` — Correct research, resume and cleanup guidance. Check AC5, AC18 as applicable.

## Acceptance Criteria

Covers: AC5, AC18

- [ ] All brief variants keep resumable drafts shared and isolate disposable material.
- [ ] Guides and sandbox rules agree on the exact grant, Git exclusions, operator cleanup and Jira exceptions.
- [ ] Verify the host-applied sources against each twin, including staging, resume and private output paths. Record the host commit before regeneration.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py::test_native_settings_allow_research_root -q`
- `pytest tests/sdd_scripts/test_prune_intake.py::test_prune_from_linked_checkout -q`

## Test Specification

Review the eight tracked sources for stale staging or cleanup instructions and confirm the two sandbox boundary regressions. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and the host-only steps above and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6895
- Feature: private-sdd-research
- Implementation SHA: ab266b9eaf6f91bcceb6c2d1786b680d04034c46
- Closed at (UTC): 2026-12-30T11:08:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_commit | 76c3c6f954 |
| verification | Verified all three brief variants, shared handoff, isolated scratch, Jira publication and both sandbox guides. Both boundary tests passed. |
