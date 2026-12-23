# TASK-6771: Publish Jira intents from the three authoring hosts

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6768
**Assigned-to**: unassigned

## Context

Apply the publication instructions at each verified initial commit step. Resolve command operands to the actual in-scope paths and branch. Keep promoted design research, intake files, task files and indexes in their existing staging sets.

## Scope

**Ladder**: | M3: Authoring procedures | R2 | Spec and brief commit steps at `.claude/commands/sdd-spec.md:733`, `.claude/commands/sdd-brief.md:163` | G1, AC1–AC2 | invoke the shared entry point at publication | ~20 |

TASK-6768 supplies prepare and dispatch CLI, stdout path and exit status

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `.agent/workflows/sdd-spec.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `.agents/skills/sdd-spec/SKILL.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `.agent/workflows/sdd-brief.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | Publish Jira intents from the three authoring hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | Publish Jira intents from the three authoring hosts |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing file imports. No new import is required by the blueprint.

### Existing Signatures to Use

Use the verified publication or documentation anchors below.

### Does NOT Exist

Automatic Jira prepare/dispatch in spec and brief authoring steps on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-spec/SKILL.md",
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
      "path": ".agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6771",
  "spec_path": "sdd/specs/sdd-jira-auto-create.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md",
      "action": "modify",
      "expected_sha256": "c628d894f68782b829d9f71573c1597183370bb665953830414a7ffde417fa3e",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-1"
      ]
    },
    {
      "path": ".agent/workflows/sdd-spec.md",
      "action": "modify",
      "expected_sha256": "d7f5bcd6a84de5de43fa0b13ce0e162b1bcc4ce4bcd96409a799dae8eccceea2",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-2"
      ]
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md",
      "action": "modify",
      "expected_sha256": "d7f5bcd6a84de5de43fa0b13ce0e162b1bcc4ce4bcd96409a799dae8eccceea2",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-3"
      ]
    },
    {
      "path": ".agents/skills/sdd-spec/SKILL.md",
      "action": "modify",
      "expected_sha256": "b8ab05af7176bf5e9c3d10ed8d3cae2e9c3e5828260fd2e094ee4074c2cc5382",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-4"
      ]
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md",
      "action": "modify",
      "expected_sha256": "b8ab05af7176bf5e9c3d10ed8d3cae2e9c3e5828260fd2e094ee4074c2cc5382",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-5"
      ]
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md",
      "action": "modify",
      "expected_sha256": "5b1e6df55dd5ea01d5504c3dae5db7f1729faf6358541fb46b14830a0143f0dc",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-6"
      ]
    },
    {
      "path": ".agent/workflows/sdd-brief.md",
      "action": "modify",
      "expected_sha256": "f39997b17a7cf7955ce32c44017957a6a77a8a539534ed796b0b44bf3e50d623",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-7"
      ]
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md",
      "action": "modify",
      "expected_sha256": "f39997b17a7cf7955ce32c44017957a6a77a8a539534ed796b0b44bf3e50d623",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-8"
      ]
    },
    {
      "path": ".agents/skills/sdd-brief/SKILL.md",
      "action": "modify",
      "expected_sha256": "6ceab8acc2f88f00174bfd95f391fe66e8a6c45727a59be27b7141ff68801ae3",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-9"
      ]
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md",
      "action": "modify",
      "expected_sha256": "6ceab8acc2f88f00174bfd95f391fe66e8a6c45727a59be27b7141ff68801ae3",
      "planned_changes": "Integrate the decided publication sequence at the verified commit step; update its staging allowlist and successful-push branch.",
      "blocks": [
        "publish-10"
      ]
    }
  ],
  "references": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md",
      "sha256": "c628d894f68782b829d9f71573c1597183370bb665953830414a7ffde417fa3e",
      "start_line": 733,
      "end_line": 815,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": ".agent/workflows/sdd-spec.md",
      "sha256": "d7f5bcd6a84de5de43fa0b13ce0e162b1bcc4ce4bcd96409a799dae8eccceea2",
      "start_line": 737,
      "end_line": 819,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md",
      "sha256": "d7f5bcd6a84de5de43fa0b13ce0e162b1bcc4ce4bcd96409a799dae8eccceea2",
      "start_line": 737,
      "end_line": 819,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": ".agents/skills/sdd-spec/SKILL.md",
      "sha256": "b8ab05af7176bf5e9c3d10ed8d3cae2e9c3e5828260fd2e094ee4074c2cc5382",
      "start_line": 186,
      "end_line": 198,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md",
      "sha256": "b8ab05af7176bf5e9c3d10ed8d3cae2e9c3e5828260fd2e094ee4074c2cc5382",
      "start_line": 186,
      "end_line": 198,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md",
      "sha256": "5b1e6df55dd5ea01d5504c3dae5db7f1729faf6358541fb46b14830a0143f0dc",
      "start_line": 163,
      "end_line": 181,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": ".agent/workflows/sdd-brief.md",
      "sha256": "f39997b17a7cf7955ce32c44017957a6a77a8a539534ed796b0b44bf3e50d623",
      "start_line": 167,
      "end_line": 185,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md",
      "sha256": "f39997b17a7cf7955ce32c44017957a6a77a8a539534ed796b0b44bf3e50d623",
      "start_line": 167,
      "end_line": 185,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": ".agents/skills/sdd-brief/SKILL.md",
      "sha256": "6ceab8acc2f88f00174bfd95f391fe66e8a6c45727a59be27b7141ff68801ae3",
      "start_line": 42,
      "end_line": 43,
      "purpose": "Publication staging, push and handoff context"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md",
      "sha256": "6ceab8acc2f88f00174bfd95f391fe66e8a6c45727a59be27b7141ff68801ae3",
      "start_line": 42,
      "end_line": 43,
      "purpose": "Publication staging, push and handoff context"
    }
  ],
  "implementation_blocks": [
    "publish-1",
    "publish-2",
    "publish-3",
    "publish-4",
    "publish-5",
    "publish-6",
    "publish-7",
    "publish-8",
    "publish-9",
    "publish-10"
  ],
  "acceptance_criteria": [
    "All six authoring procedures and their six distributed mirrors prepare only new artifacts and consume the optional path before the source commit. All dispatch only after successful push and expose pending status.",
    "Run python scripts/sdd/check_asset_sync.py --check for all six source/mirror pairs and trace one successful and one rejected push on each host. Assert stage/commit/dispatch ordering, explicit work kind, and absence of an implicit manual export. The pytest command is the manual-export no-write regression."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py::test_push_dry_run_calls_nothing",
      "-q"
    ]
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Apply the publication instructions at each verified initial commit step. Resolve command operands to the actual in-scope paths and branch. Keep promoted design research, intake files, task files and indexes in their existing staging sets.
2. Update each local stage-only guard and expected cached-path comment to include exactly the returned intent. Preserve unrelated staging protections, existing failure paths, manual Jira export, and brief worker handoff. Place dispatch in the successful-push path, including subsequent successful publications.
3. Mirror each change into the corresponding shipped procedure. Check publication ordering and parity between source and installed forms for all three hosts.
4. For the two host-owned Claude commands, the implementation host applies the matching shipped Claude edit in the feature checkout once the CLI is available. The worker verifies both against the packaged content before acceptance. If a host edit is pending, report the exact path and pause completion. Preserve any repository-only path transformations used by scripts/sdd/check_asset_sync.py.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` (MODIFY)

Anchor (1 occurrence): ### 6. Commit the Spec

```text id=publish-1 path=packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md
On first publication of a new spec, keep the direct or intake work kind before flow normalization. Default to feature and select enhancement only when explicitly classified. From the publishing checkout run `python -m parrot.sdd.jira_auto prepare "$spec" --work-kind "$work_kind"`, using the actual spec path and retained kind. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `.agent/workflows/sdd-spec.md` (MODIFY)

Anchor (1 occurrence): ### 6. Commit the Spec

```text id=publish-2 path=.agent/workflows/sdd-spec.md
On first publication of a new spec, keep the direct or intake work kind before flow normalization. Default to feature and select enhancement only when explicitly classified. From the publishing checkout run `python -m parrot.sdd.jira_auto prepare "$spec" --work-kind "$work_kind"`, using the actual spec path and retained kind. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` (MODIFY)

Anchor (1 occurrence): ### 6. Commit the Spec

```text id=publish-3 path=packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md
On first publication of a new spec, keep the direct or intake work kind before flow normalization. Default to feature and select enhancement only when explicitly classified. From the publishing checkout run `python -m parrot.sdd.jira_auto prepare "$spec" --work-kind "$work_kind"`, using the actual spec path and retained kind. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `.agents/skills/sdd-spec/SKILL.md` (MODIFY)

Anchor (1 occurrence): 11. Commit:

```text id=publish-4 path=.agents/skills/sdd-spec/SKILL.md
On first publication of a new spec, keep the direct or intake work kind before flow normalization. Default to feature and select enhancement only when explicitly classified. From the publishing checkout run `python -m parrot.sdd.jira_auto prepare "$spec" --work-kind "$work_kind"`, using the actual spec path and retained kind. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` (MODIFY)

Anchor (1 occurrence): 11. Commit:

```text id=publish-5 path=packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md
On first publication of a new spec, keep the direct or intake work kind before flow normalization. Default to feature and select enhancement only when explicitly classified. From the publishing checkout run `python -m parrot.sdd.jira_auto prepare "$spec" --work-kind "$work_kind"`, using the actual spec path and retained kind. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` (MODIFY)

Anchor (1 occurrence): ### 11. Commit and Push from the Worktree

```text id=publish-6 path=packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md
In the brief worktree on first publication, run `python -m parrot.sdd.jira_auto prepare "$brief" --work-kind hotfix` with the actual brief path. Pass through Jira-source and ledger-source metadata for adoption or group references. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `.agent/workflows/sdd-brief.md` (MODIFY)

Anchor (1 occurrence): ### 11. Commit and Push from the Worktree

```text id=publish-7 path=.agent/workflows/sdd-brief.md
In the brief worktree on first publication, run `python -m parrot.sdd.jira_auto prepare "$brief" --work-kind hotfix` with the actual brief path. Pass through Jira-source and ledger-source metadata for adoption or group references. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` (MODIFY)

Anchor (1 occurrence): ### 11. Commit and Push from the Worktree

```text id=publish-8 path=packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md
In the brief worktree on first publication, run `python -m parrot.sdd.jira_auto prepare "$brief" --work-kind hotfix` with the actual brief path. Pass through Jira-source and ledger-source metadata for adoption or group references. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `.agents/skills/sdd-brief/SKILL.md` (MODIFY)

Anchor (1 occurrence): 11. **Commit and push from `<wt>`**: stage only the brief, tasks and index; commit `sdd: add brief for <KEY> — <slug>`; `git -C <wt> push -u origin <branch>`.

```text id=publish-9 path=.agents/skills/sdd-brief/SKILL.md
In the brief worktree on first publication, run `python -m parrot.sdd.jira_auto prepare "$brief" --work-kind hotfix` with the actual brief path. Pass through Jira-source and ledger-source metadata for adoption or group references. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` (MODIFY)

Anchor (1 occurrence): 11. **Commit and push from `<wt>`**: stage only the brief, tasks and index; commit `sdd: add brief for <KEY> — <slug>`; `git -C <wt> push -u origin <branch>`.

```text id=publish-10 path=packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md
In the brief worktree on first publication, run `python -m parrot.sdd.jira_auto prepare "$brief" --work-kind hotfix` with the actual brief path. Pass through Jira-source and ledger-source metadata for adoption or group references. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
```

### Host-owned source edits and verification

- `.claude/commands/sdd-spec.md` — anchor (one occurrence) ### 6. Commit the Spec. On first publication of a new spec, keep the direct or intake work kind before flow normalization. Default to feature and select enhancement only when explicitly classified. From the publishing checkout run `python -m parrot.sdd.jira_auto prepare "$spec" --work-kind "$work_kind"`, using the actual spec path and retained kind. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push. Compare the exact staging scope and push-success path to its shipped counterpart.
- `.claude/commands/sdd-brief.md` — anchor (one occurrence) ### 11. Commit and Push from the Worktree. In the brief worktree on first publication, run `python -m parrot.sdd.jira_auto prepare "$brief" --work-kind hotfix` with the actual brief path. Pass through Jira-source and ledger-source metadata for adoption or group references. Capture stdout as a single optional path and keep diagnostics visible. If a path is returned, include exactly that path with the existing authorized artifacts using `git add -- "$intent"` and verify the cached names. On a configuration error report the setting and preserve publication of the source. After a successful push, run `python -m parrot.sdd.jira_auto dispatch --ref "$published_branch"` in the same checkout using the branch just pushed. Report pending/conflict status with that retry command and continue the existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push. Compare the exact staging scope and push-success path to its shipped counterpart.

### FILL IN checklist

- [ ] All six authoring procedures and their six distributed mirrors prepare only new artifacts and consume the optional path before the source commit. All dispatch only after successful push and expose pending status.
- [ ] Run python scripts/sdd/check_asset_sync.py --check for all six source/mirror pairs and trace one successful and one rejected push on each host. Assert stage/commit/dispatch ordering, explicit work kind, and absence of an implicit manual export. The pytest command is the manual-export no-write regression.

## Acceptance Criteria

- [ ] All six authoring procedures and their six distributed mirrors prepare only new artifacts and consume the optional path before the source commit. All dispatch only after successful push and expose pending status.
- [ ] Run python scripts/sdd/check_asset_sync.py --check for all six source/mirror pairs and trace one successful and one rejected push on each host. Assert stage/commit/dispatch ordering, explicit work kind, and absence of an implicit manual export. The pytest command is the manual-export no-write regression.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py::test_push_dry_run_calls_nothing -q`

## Test Specification

For the two host-owned Claude commands, the implementation host applies the matching shipped Claude edit in the feature checkout once the CLI is available. The worker verifies both against the packaged content before acceptance. If a host edit is pending, report the exact path and pause completion. Preserve any repository-only path transformations used by scripts/sdd/check_asset_sync.py.

## Completion Note


- Task: TASK-6771
- Feature: sdd-jira-auto-create
- Implementation SHA: c05b2ea317577cc83dd99f9bbc0902b8bba7f7e6
- Closed at (UTC): 2026-12-23T11:38:43+00:00
- Fix commits: 4d78106c83ec9d1dbbc1eaf3ee2de5500fad1538

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 2 · Duration: n/a · Tokens: n/a |
