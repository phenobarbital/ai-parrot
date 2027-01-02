# TASK-6985: Documentation — standing memory and generated conventions

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6955, TASK-6956, TASK-6957, TASK-6967, TASK-6960, TASK-6958, TASK-6961, TASK-6969, TASK-6962, TASK-6974, TASK-6973, TASK-6966, TASK-6983, TASK-6984, TASK-6965, TASK-6964, TASK-6972, TASK-6971, TASK-6981, TASK-6982, TASK-6968, TASK-6979
**Assigned-to**: unassigned

## Context

§3 M13 · Documentation. Use the existing wiki section and defining-module references so the generated site resolves the API links.

TASK-6955 supplies StandingNote and StandingStore. TASK-6956 supplies render_index. TASK-6957 supplies StandingLintReport. TASK-6967 supplies standing index and lint. TASK-6960 supplies RulePack and load_packs. TASK-6958 supplies StackProfile and detect_stack. TASK-6961 supplies render_conventions. TASK-6969 supplies generate_conventions and GeneratedOutcome. TASK-6962 supplies conventions_extra_targets. TASK-6974 supplies --regenerate-conventions. TASK-6973 supplies project_conventions_gaps. TASK-6966 supplies file-scoped dispatcher behavior. TASK-6983 supplies staging, packet and rename checks. TASK-6984 supplies the host-applied coder policy. TASK-6965 supplies task_files_for_brief fallback. TASK-6964 supplies loader marker filtering. TASK-6972 supplies receipt application behavior. TASK-6971 supplies dry-run actions. TASK-6981 supplies write refusal for standing paths. TASK-6982 supplies protected standing prefix. TASK-6968 supplies generated and packs receipt entries. TASK-6979 supplies the tracked receipt and package fallback used in the documentation examples.

## Scope

**Ladder**: R7 · reuses Does NOT Exist `wiki/memory/standing-memory.md` (query: `ls wiki/memory wiki/sdd-tooling/sdd`) · est. ~0 LOC

- Standing memory.
- Generated conventions.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/memory/standing-memory.md` | CREATE | Standing memory |
| `wiki/sdd-tooling/sdd/generated-conventions.md` | CREATE | Generated conventions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

No new imports. Use the existing file context and the listed commands.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/conventions.py:61` · `load_project_conventions` · `def load_project_conventions( cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES, ) -> str:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1846` · `install_sdd_integration` · `def install_sdd_integration( root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False, dry_run: bool = False, portable: bool | None = None, base_branch: str | None = None, push_base: bool = False, hotfix_base: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, ) -> list[str]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1730` · `project_conventions_gaps` · `def project_conventions_gaps(root: Path) -> tuple[str, str] | None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:28` · `is_protected_sdd_path` · `def is_protected_sdd_path(path: str) -> bool:`

### Does NOT Exist

- Neither page exists. Do not add a new wiki section, proposal commands or Spec 2 APIs.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/memory/standing-memory.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/sdd-tooling/sdd/generated-conventions.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#load_project_conventions",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#install_sdd_integration",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#project_conventions_gaps",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#is_protected_sdd_path"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

### Steps (in order)

1. Use sdd/templates/techwiki-page.md for both pages. Check links against the defining modules and the actual CLI so examples match the implemented API.
2. Show the safe preview and explain the consequences of applying regeneration. Check both page titles and cross-links with the spec-scoped checker. Existing memory and sdd-tooling sections are already indexed.

### `wiki/memory/standing-memory.md` (CREATE)

```markdown
---
title: Standing memory
summary: Maintain project notes and check the generated index.
---

# Standing memory

## Purpose
Maintain project notes and check the generated index.

## Public API
- [StandingNote](ref:parrot.memory.standing.models)
- [StandingStore](ref:parrot.memory.standing.store)
- [render_index](ref:parrot.memory.standing.render)
- [StandingLintReport](ref:parrot.memory.standing.lint)

## Configuration & Parameters
FILL IN: Show a complete safe note, id/stem matching, sections, lifecycle, ADR sources, overrides, 60 active notes and 800 index tokens.

## Usage Examples
    wikitoolkit standing index --check
    wikitoolkit standing lint --json
    wikitoolkit standing index

## Gotchas
FILL IN: Explain each lint finding, warning severity, safe repair, deletion, CLI exits, owner-only changes and coder delivery guards.

## Related
[Generated conventions](../sdd-tooling/sdd/generated-conventions.md)
```

**Why** — Use the existing wiki section and defining-module references so the generated site resolves the API links.

### `wiki/sdd-tooling/sdd/generated-conventions.md` (CREATE)

```markdown
---
title: Generated conventions
summary: Generate and maintain scoped repository rules with the SDD installer.
---

# Generated conventions

## Purpose
Generate and maintain scoped repository rules with the SDD installer.

## Public API
- [RulePack](ref:parrot.sdd.conventions.packs)
- [detect_stack](ref:parrot.sdd.conventions.detect)
- [render_conventions](ref:parrot.sdd.conventions.render)
- [generate_conventions](ref:parrot.sdd.conventions.generate)

## Configuration & Parameters
FILL IN: Describe all packs, ~/.parrot/rules/packs/, precedence and invalid files, tracked signals, commands, seed pre-fill, extra and reserved targets.

## Usage Examples
    parrot sdd install --dry-run
    parrot sdd install --regenerate-conventions --dry-run

## Gotchas
FILL IN: Show render order, markers, 8,000 bytes, literal dollars, overrides, receipt commits, drift, edited-file safety, valid empty retirement, normal regeneration, scoped seats and Claude.

## Related
[Standing memory](../../memory/standing-memory.md)
```

**Why** — Use the existing wiki section and defining-module references so the generated site resolves the API links.

### FILL IN checklist

- [ ] `standing-memory.md` — Standing memory. Follow M13 and the criteria below.
- [ ] `generated-conventions.md` — Generated conventions. Follow M13 and the criteria below.

## Acceptance Criteria

Covers: AC32

- [ ] `parrot sdd techwiki check` passes with the two pages of §10.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/memory-design-standing.spec.md --root .`

## Test Specification

Show the safe preview and explain the consequences of applying regeneration. Check both page titles and cross-links with the spec-scoped checker. Existing memory and sdd-tooling sections are already indexed.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6985
- Feature: memory-design-standing
- Implementation SHA: cd7d6784768ceda7d0600fd4158e2ae979415e36
- Closed at (UTC): 2027-01-01T02:23:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 (gpt-6.1-terra stopped on a stale contract) · Duration: 360s · Tokens: n/a |
