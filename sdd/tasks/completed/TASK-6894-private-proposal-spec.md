# TASK-6894: Move proposal and spec workflows to private runs

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6893
**Assigned-to**: unassigned

## Context

Proposal and spec commands currently stage ignored evidence. Their six host variants also describe promotion of entire contribution directories.

**Host session required.** The command sources `.claude/commands/sdd-proposal.md`, `.claude/commands/sdd-spec.md` are protected by `parrot/flows/dev_loop/protected_paths.py`. Run this task from the host on the feature branch. Apply and commit those blueprint edits there first. A worker verifies those edits and never writes those paths. Record the host commit and verification in completion evidence.

## Scope

**Ladder**: R6 · reuses existing command text and the primary-checkout idiom · est. ~0 LOC

- Apply the root idiom inside each independent shell block so a resumed session does not rely on inherited variables.

**NOT in scope** — Changes beyond the table and the host-applied sources above, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agent/workflows/sdd-proposal.md` | MODIFY | Update proposal state, consultation and commit instructions |
| `.agents/skills/sdd-proposal/SKILL.md` | MODIFY | Update proposal state, consultation and commit instructions |
| `.agent/workflows/sdd-spec.md` | MODIFY | Update spec state, consultation and commit instructions |
| `.agents/skills/sdd-spec/SKILL.md` | MODIFY | Update spec state, consultation and commit instructions |
| `packages/ai-parrot/tests/sdd/test_consult_step_twins.py` | MODIFY | Assert returned-run triage and collision safety across all six instructions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

- `packages/ai-parrot/tests/sdd/test_consult_step_twins.py:29` — `_REQUIRED_STRINGS`
- `packages/ai-parrot/tests/sdd/test_consult_step_twins.py:38` — `_SPEC_ONLY_STRINGS`
- `packages/ai-parrot/tests/sdd/test_consult_step_twins.py:65` — `def test_contribution_path_reference(rel_path: str) -> None`
- `packages/ai-parrot/tests/sdd/test_consult_step_twins.py:130` — `def test_spec_commit_promotes_contributions() -> None`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:185` — `async def consult(*, repo_root: Path, doc: Path, feature_id: str | None, registry: Any, scopes: dict[str, ScopeGrid]) -> list[Path]`

### Does NOT Exist

- No research-root CLI or latest-run selector exists. Use Git and the returned paths.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".agent/workflows/sdd-proposal.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-proposal/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-spec/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_consult_step_twins.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_consult_step_twins.py#_REQUIRED_STRINGS",
    "sym:packages/ai-parrot/tests/sdd/test_consult_step_twins.py#_SPEC_ONLY_STRINGS",
    "sym:packages/ai-parrot/tests/sdd/test_consult_step_twins.py#test_contribution_path_reference",
    "sym:packages/ai-parrot/tests/sdd/test_consult_step_twins.py#test_spec_commit_promotes_contributions",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#consult"
  ]
}
```

## Implementation Notes

TASK-6893 establishes consult output paths and feature-scoped run layout.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Apply the root idiom inside each independent shell block so a resumed session does not rely on inherited variables.
2. Revise prose, examples, expected staging sets and shell commands together. Preserve Jira intents and limit every move to the selected run.
3. Compare all six variants with a synthetic empty result, scoped result and destination collision. Check resume with scratch absent.

### `.claude/commands/sdd-proposal.md` (host-applied)

```text
# .claude/commands/sdd-proposal.md:88 · occurrences: 1 (grep -Fc)
# Anchor: STATE_DIR="sdd/state/${FEAT_ID}"
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

STATE_DIR="$RESEARCH/${FEAT_ID}"
# Resume from "$STATE_DIR/state.json". Redirect sources, lanes, findings and synthesis.
# Stage only the tracked proposal and any applicable Jira intent. Correct the audit summary.

Triage only paths printed by this invocation of experts consult.
Promote only .contributions/<doc-slug>/<run-id> to <FEAT-ID>/contributions/<run-id>
under the same shared root. Skip empty, failed and already scoped runs.
Use no-replace moves for every promotion. Warn and preserve both sides on failure.
Never infer by time, move a parent, stage evidence, upload scratch or copy a scratch tree.
```

**Why** — Every host must resume the same run and preserve concurrent sessions. Restate decisions with sanitized evidence in the tracked document.

### `.agent/workflows/sdd-proposal.md` (MODIFY)

```text
# .agent/workflows/sdd-proposal.md:53 · occurrences: 1 (grep -Fc)
# Anchor: - **State persists** under `sdd/state/<FEAT-ID>/` for resumability and audit.
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

STATE_DIR="$RESEARCH/${FEAT_ID}"
# Resume from "$STATE_DIR/state.json". Redirect sources, lanes, findings and synthesis.
# Stage only the tracked proposal and any applicable Jira intent. Correct the audit summary.

Triage only paths printed by this invocation of experts consult.
Promote only .contributions/<doc-slug>/<run-id> to <FEAT-ID>/contributions/<run-id>
under the same shared root. Skip empty, failed and already scoped runs.
Use no-replace moves for every promotion. Warn and preserve both sides on failure.
Never infer by time, move a parent, stage evidence, upload scratch or copy a scratch tree.
```

**Why** — Every host must resume the same run and preserve concurrent sessions. Restate decisions with sanitized evidence in the tracked document.

### `.agents/skills/sdd-proposal/SKILL.md` (MODIFY)

```text
# .agents/skills/sdd-proposal/SKILL.md:40 · occurrences: 1 (grep -Fc)
# Anchor: - Persist state under `sdd/state/<FEAT-ID>/`.
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

STATE_DIR="$RESEARCH/${FEAT_ID}"
# Resume from "$STATE_DIR/state.json". Redirect sources, lanes, findings and synthesis.
# Stage only the tracked proposal and any applicable Jira intent. Correct the audit summary.

Triage only paths printed by this invocation of experts consult.
Promote only .contributions/<doc-slug>/<run-id> to <FEAT-ID>/contributions/<run-id>
under the same shared root. Skip empty, failed and already scoped runs.
Use no-replace moves for every promotion. Warn and preserve both sides on failure.
Never infer by time, move a parent, stage evidence, upload scratch or copy a scratch tree.
```

**Why** — Every host must resume the same run and preserve concurrent sessions. Restate decisions with sanitized evidence in the tracked document.

### `.claude/commands/sdd-spec.md` (host-applied)

```text
# .claude/commands/sdd-spec.md:265 · occurrences: 1 (grep -Fc)
# Anchor: DR="sdd/state/.design_research/<feature-name>-${RUN_ID}"
# .claude/commands/sdd-spec.md:799 · occurrences: 1 (grep -Fc)
# Anchor: CONTRIB_STAGING="sdd/state/.contributions"
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

DR="$RESEARCH/.design_research/<feature-name>-$RUN_ID"
CONTRIB_STAGING="$RESEARCH/.contributions"
# Move only this intake and design run to the feature intake and design_research locations.
# Keep the spec and applicable Jira intents in staging instructions and expected lists.

Triage only paths printed by this invocation of experts consult.
Promote only .contributions/<doc-slug>/<run-id> to <FEAT-ID>/contributions/<run-id>
under the same shared root. Skip empty, failed and already scoped runs.
Use no-replace moves for every promotion. Warn and preserve both sides on failure.
Never infer by time, move a parent, stage evidence, upload scratch or copy a scratch tree.
```

**Why** — Every host must resume the same run and preserve concurrent sessions. Restate decisions with sanitized evidence in the tracked document.

### `.agent/workflows/sdd-spec.md` (MODIFY)

```text
# .agent/workflows/sdd-spec.md:61 · occurrences: 1 (grep -Fc)
# Anchor: under `sdd/state/.intake/<slug>-<RUN_ID>/` (git-ignored; pruned after 10 days
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

DR="$RESEARCH/.design_research/<feature-name>-$RUN_ID"
CONTRIB_STAGING="$RESEARCH/.contributions"
# Move only this intake and design run to the feature intake and design_research locations.
# Keep the spec and applicable Jira intents in staging instructions and expected lists.

Triage only paths printed by this invocation of experts consult.
Promote only .contributions/<doc-slug>/<run-id> to <FEAT-ID>/contributions/<run-id>
under the same shared root. Skip empty, failed and already scoped runs.
Use no-replace moves for every promotion. Warn and preserve both sides on failure.
Never infer by time, move a parent, stage evidence, upload scratch or copy a scratch tree.
```

**Why** — Every host must resume the same run and preserve concurrent sessions. Restate decisions with sanitized evidence in the tracked document.

### `.agents/skills/sdd-spec/SKILL.md` (MODIFY)

```text
# .agents/skills/sdd-spec/SKILL.md:95 · occurrences: 1 (grep -Fc)
# Anchor: before drafting the spec. The command writes findings to `sdd/state/.contributions/<doc-slug>/`.
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

DR="$RESEARCH/.design_research/<feature-name>-$RUN_ID"
CONTRIB_STAGING="$RESEARCH/.contributions"
# Move only this intake and design run to the feature intake and design_research locations.
# Keep the spec and applicable Jira intents in staging instructions and expected lists.

Triage only paths printed by this invocation of experts consult.
Promote only .contributions/<doc-slug>/<run-id> to <FEAT-ID>/contributions/<run-id>
under the same shared root. Skip empty, failed and already scoped runs.
Use no-replace moves for every promotion. Warn and preserve both sides on failure.
Never infer by time, move a parent, stage evidence, upload scratch or copy a scratch tree.
```

**Why** — Every host must resume the same run and preserve concurrent sessions. Restate decisions with sanitized evidence in the tracked document.

### `packages/ai-parrot/tests/sdd/test_consult_step_twins.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_consult_step_twins.py:65 · occurrences: 1 (grep -Fc)
# Anchor: def test_contribution_path_reference(rel_path: str) -> None:
# Update _REQUIRED_STRINGS and _SPEC_ONLY_STRINGS with the shared run layouts.
# FILL IN: AC3 and AC5 replace old path checks in test_contribution_path_reference and
# test_spec_commit_promotes_contributions. Assert skip cases, no-replace semantics and
# absence of parent-wide copies while preserving the existing ordering and triage checks.
```

**Why** — A single stale twin would direct one host to publish or mix runs.

### FILL IN checklist

- [ ] `sdd-proposal.md` — Update proposal state, consultation and commit instructions. Check AC3, AC5, AC18 as applicable.
- [ ] `sdd-proposal.md` — Update proposal state, consultation and commit instructions. Check AC3, AC5, AC18 as applicable.
- [ ] `SKILL.md` — Update proposal state, consultation and commit instructions. Check AC3, AC5, AC18 as applicable.
- [ ] `sdd-spec.md` — Update spec state, consultation and commit instructions. Check AC3, AC5, AC18 as applicable.
- [ ] `sdd-spec.md` — Update spec state, consultation and commit instructions. Check AC3, AC5, AC18 as applicable.
- [ ] `SKILL.md` — Update spec state, consultation and commit instructions. Check AC3, AC5, AC18 as applicable.
- [ ] `test_consult_step_twins.py` — Assert returned-run triage and collision safety across all six instructions. Check AC3, AC5, AC18 as applicable.

## Acceptance Criteria

Covers: AC3, AC5, AC18

- [ ] All hosts resolve shared state and resume the selected feature. No private inputs are staged or copied to logs.
- [ ] Triage and promotion affect one returned run only. Collisions and failures preserve both directories and warn.
- [ ] Only the documented public deliverables and applicable Jira intents appear in staging examples.
- [ ] Verify the host-applied sources against each twin, including staging, resume and private output paths. Record the host commit before regeneration.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_consult_step_twins.py -q`
- `pytest tests/sdd_scripts/test_proposal_parallel.py::test_dedup_audit_directory -q`

## Test Specification

Compare all six variants with a synthetic empty result, scoped result and destination collision. Check resume with scratch absent. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and the host-only steps above and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6894
- Feature: private-sdd-research
- Implementation SHA: c0f128dfc41f1ac3e712736afbd78c71b9920080
- Closed at (UTC): 2026-12-30T11:07:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_commit | 76c3c6f954 |
| verification | Verified six variants, shared resume without scratch, returned runs, skip cases, no-replace collisions and public staging. 64 tests passed. |
