# TASK-6897: Regenerate and compare packaged SDD assets

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6894, TASK-6895, TASK-6896
**Assigned-to**: unassigned

## Context

The installed wheel must deliver the same privacy instructions as the repository.

## Scope

**Ladder**: R6 · reuses existing command text and the primary-checkout idiom · est. ~0 LOC

- Regenerate once with `python scripts/sdd/check_asset_sync.py --write` from the repository root to use the canonical mapping.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-proposal.md` | MODIFY | Synchronize .claude/commands/sdd-proposal.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-proposal.md` | MODIFY | Synchronize .agent/workflows/sdd-proposal.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-proposal/SKILL.md` | MODIFY | Synchronize .agents/skills/sdd-proposal/SKILL.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` | MODIFY | Synchronize .claude/commands/sdd-spec.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` | MODIFY | Synchronize .agent/workflows/sdd-spec.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` | MODIFY | Synchronize .agents/skills/sdd-spec/SKILL.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | Synchronize .claude/commands/sdd-brief.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | Synchronize .agent/workflows/sdd-brief.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | Synchronize .agents/skills/sdd-brief/SKILL.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` | MODIFY | Synchronize sdd/WORKFLOW.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/CODEX.md` | MODIFY | Synchronize docs/sdd/CODEX.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/rules/worktree-management.md` | MODIFY | Synchronize .claude/rules/worktree-management.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/proposal.md` | MODIFY | Synchronize sdd/templates/proposal.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md` | MODIFY | Synchronize sdd/templates/spec.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` | MODIFY | Synchronize sdd/templates/task.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.procedure.md` | MODIFY | Synchronize sdd/templates/intake.procedure.md |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.schema.json` | MODIFY | Synchronize sdd/templates/intake.schema.json |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/state.schema.json` | MODIFY | Synchronize sdd/templates/state.schema.json |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

Use the exact text anchors and line numbers below. No Python API changes.

### Does NOT Exist

- No generated twin for docs/sdd/WORKFLOW.md or the separate worktree-management skill exists. See scripts/sdd/check_asset_sync.py lines 35–66 and 283–300.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-proposal.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-proposal.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-proposal/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md",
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
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/CODEX.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/rules/worktree-management.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/proposal.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.procedure.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.schema.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/state.schema.json",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

TASK-6894 updates the proposal and spec sources. TASK-6895 updates brief, workflow, worktree rule and Codex guide sources. TASK-6896 updates six template sources. Exclusive regeneration rewrites the shared packaged asset tree.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Regenerate once with `python scripts/sdd/check_asset_sync.py --write` from the repository root to use the canonical mapping.
2. Mechanically mirror the reviewed Codex guide as shown because PACKAGED_ONLY skips it. Never hand-edit packaged text. The manifest contains paths and hosts only, so no change is expected.
3. Run `python scripts/sdd/check_asset_sync.py --check` and compare each pair below. Reject extra generated changes and any new manifest entry.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-proposal.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-proposal.md:88 · occurrences: 1 (grep -Fc)
# Anchor: STATE_DIR="sdd/state/${FEAT_ID}"
cmp .claude/commands/sdd-proposal.md packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-proposal.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-proposal.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-proposal.md:53 · occurrences: 1 (grep -Fc)
# Anchor: - **State persists** under `sdd/state/<FEAT-ID>/` for resumability and audit.
cmp .agent/workflows/sdd-proposal.md packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-proposal.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-proposal/SKILL.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-proposal/SKILL.md:40 · occurrences: 1 (grep -Fc)
# Anchor: - Persist state under `sdd/state/<FEAT-ID>/`.
cmp .agents/skills/sdd-proposal/SKILL.md packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-proposal/SKILL.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md:265 · occurrences: 1 (grep -Fc)
# Anchor: DR="sdd/state/.design_research/<feature-name>-${RUN_ID}"
cmp .claude/commands/sdd-spec.md packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md:61 · occurrences: 1 (grep -Fc)
# Anchor: under `sdd/state/.intake/<slug>-<RUN_ID>/` (git-ignored; pruned after 10 days
cmp .agent/workflows/sdd-spec.md packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md:95 · occurrences: 1 (grep -Fc)
# Anchor: before drafting the spec. The command writes findings to `sdd/state/.contributions/<doc-slug>/`.
cmp .agents/skills/sdd-spec/SKILL.md packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md:131 · occurrences: 1 (grep -Fc)
# Anchor: 1. **Stage the plan.** Render `sdd/templates/plan.md` to `sdd/state/.brief/<slug>-<RUN_ID>/plan.md` (this replaces
cmp .claude/commands/sdd-brief.md packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md:135 · occurrences: 1 (grep -Fc)
# Anchor: 1. **Stage the plan.** Render `sdd/templates/plan.md` to `sdd/state/.brief/<slug>-<RUN_ID>/plan.md` (this replaces
cmp .agent/workflows/sdd-brief.md packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md:41 · occurrences: 1 (grep -Fc)
# Anchor: 8. **Stage the draft** under `sdd/state/.brief/<slug>-<RUN_ID>/` (git-ignored).
cmp .agents/skills/sdd-brief/SKILL.md packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md:30 · occurrences: 1 (grep -Fc)
# Anchor: writes `sdd/proposals/<feature>.proposal.md` (research state under `sdd/state/<FEAT-ID>/`).
cmp sdd/WORKFLOW.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/CODEX.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/CODEX.md:175 · occurrences: 1 (grep -Fc)
# Anchor: 3. Persists findings under `sdd/state/<FEAT-ID>/`.
cp docs/sdd/CODEX.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/CODEX.md
cmp docs/sdd/CODEX.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/CODEX.md
```

**Why** — The PACKAGED_ONLY map skips this twin during --write. Copy the reviewed source mechanically and compare bytes.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/rules/worktree-management.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/claude/rules/worktree-management.md:55 · occurrences: 1 (grep -Fc)
# Anchor: the primary checkout's `.parrot/experience/` directory
cmp .claude/rules/worktree-management.md packages/ai-parrot/src/parrot/sdd/_assets/claude/rules/worktree-management.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/proposal.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/proposal.md:22 · occurrences: 1 (grep -Fc)
# Anchor: research_state:
cmp sdd/templates/proposal.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/proposal.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md:424 · occurrences: 1 (grep -Fc)
# Anchor: > · Transcript: `sdd/state/<FEAT-ID>/design_research/`
cmp sdd/templates/spec.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md:13 · occurrences: 1 (grep -Fc)
# Anchor: ## Context
cmp sdd/templates/task.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.procedure.md` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.procedure.md:34 · occurrences: 1 (grep -Fc)
# Anchor: STAGE="sdd/state/.intake/<slug>-${RUN_ID}"
cmp sdd/templates/intake.procedure.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.procedure.md
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.schema.json` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.schema.json:5 · occurrences: 1 (grep -Fc)
# Anchor: "description": "One file per intake run: sdd/state/.intake/<slug>-<RUN_ID>/intake.json, promoted to sdd/state/<FEAT-ID>/intake/intake.json by /sdd-spec §6 (FEAT-577).",
cmp sdd/templates/intake.schema.json packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/intake.schema.json
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/state.schema.json` (MODIFY)

```text
# packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/state.schema.json:53 · occurrences: 1 (grep -Fc)
# Anchor: "description": "sdd/state/<FEAT-ID>/source.md, or sdd/state/.intake/<slug>-<RUN_ID>/source.md in /sdd-spec intake mode (FEAT-577)"
cmp sdd/templates/state.schema.json packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/state.schema.json
```

**Why** — Regenerate from the declared tracked source and compare bytes to catch silent divergence.

### FILL IN checklist

- [ ] No design gaps. Verify the anchored edit and the behavior below.

## Acceptance Criteria

Covers: AC6, AC17

- [ ] All generated twins and the packaged-only guide match the reviewed sources.
- [ ] Asset checks pass with identical mapping and no private data in the wheel.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

## Test Specification

Run `python scripts/sdd/check_asset_sync.py --check` and compare each pair below. Reject extra generated changes and any new manifest entry. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6897
- Feature: private-sdd-research
- Implementation SHA: 482c4789faaf5720e91a4a3d8bae67ee7135ff4f
- Closed at (UTC): 2026-12-30T11:09:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| verification | Verified 18 source and asset pairs byte for byte including the packaged-only Codex guide. Manifest unchanged. 34 asset tests passed. |
