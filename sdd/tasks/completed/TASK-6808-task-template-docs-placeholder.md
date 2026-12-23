# TASK-6808: Document `<NNN>` Migration Placeholder in Task Template & `/sdd-task` Instructions

**Feature**: FEAT-1085 — Fidelity Gate `<NNN>` Migration Placeholder Support
**Spec**: `sdd/specs/fixgroup-7f66aefbd89a.spec.md`
**Discovered-from**: `issue:4eb8fe5cb5db`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements Spec §3 Module 5 (`issue:4eb8fe5cb5db`, AC 15). Task authors and `/sdd-task` runs need concise documentation of the `<NNN>` migration placeholder rules so tasks declare numbered migrations correctly (`CREATE` only, filename only, single `<NNN>`, ASCII digits, 1-to-1 match, exact wins, serialize parallel tasks sharing a migration directory).

---

## Scope

**Ladder**: R6 · reuses `sdd/templates/task.md:35`, `.agents/skills/sdd-task/SKILL.md:155`, `.agent/workflows/sdd-task.md:270` · est. 0 LOC

- Add concise `<NNN>` placeholder documentation under `## Files to Create / Modify` in:
  - `sdd/templates/task.md`
  - `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` (byte-identical to `sdd/templates/task.md`)
- Add concise `<NNN>` placeholder rules to the `/sdd-task` instructions in:
  - `.agents/skills/sdd-task/SKILL.md`
  - `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` (byte-identical)
  - `.agent/workflows/sdd-task.md`
  - `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` (byte-identical)
  - `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md`
- State the exact rules consistently across all files:
  - Literal `<NNN>` may appear once in the **file name** of a `CREATE` target (e.g. `migrations/<NNN>_add_users.sql`) and matches one or more ASCII digits (`[0-9]+`).
  - Rest of path stays exact; no globs (`*`, `?`, `[]`, `{}`), no `<NNN>` in directory components, no multiple `<NNN>` tokens, no `MODIFY` `<NNN>`.
  - Each placeholder authorizes at most one changed file; exact declarations win over placeholders; protected paths (`sdd/tasks/`, `sdd/ledger/`, `.claude/` agent config) stay refused.
  - Serialize parallel tasks that declare `<NNN>` in the same directory (`depends_on` or `parallel: false`) to prevent duplicate migration numbers (`check_task_graph` warns `parallel-placeholder-collision`).

**NOT in scope**: Editing `.claude/commands/sdd-task.md` directly (host-protected agent configuration; synced from `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` on the host via `parrot sdd install` at closeout).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/templates/task.md` | MODIFY | Document `<NNN>` migration placeholder under Files to Create / Modify |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` | MODIFY | Packaged mirror of `sdd/templates/task.md` |
| `.agents/skills/sdd-task/SKILL.md` | MODIFY | Document `<NNN>` placeholder rules in `/sdd-task` skill |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` | MODIFY | Packaged mirror of `.agents/skills/sdd-task/SKILL.md` |
| `.agent/workflows/sdd-task.md` | MODIFY | Document `<NNN>` placeholder rules in AGY workflow |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` | MODIFY | Packaged mirror of `.agent/workflows/sdd-task.md` |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` | MODIFY | Packaged Claude command copy (synced to `.claude/commands/sdd-task.md` from host) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — prose and packaged asset mirrors only.

### Existing Signatures to Use
- `sdd/templates/task.md:35` — `## Files to Create / Modify`
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md:35` — `## Files to Create / Modify`
- `.agents/skills/sdd-task/SKILL.md:155` — `#### Complexity Contract (mandatory, per task)`
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md:155` — `#### Complexity Contract (mandatory, per task)`
- `.agent/workflows/sdd-task.md:270` — `### 4. Generate Tasks`
- `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md:270` — `### 4. Generate Tasks`
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md:274` — `### 4. Generate Tasks`

### Does NOT Exist
- ~~direct coder write to `.claude/commands/sdd-task.md`~~ — host-protected (`is_protected_agent_config`); edit only `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/templates/task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Pattern to Follow
- Keep each repo file and its packaged `_assets/` mirror byte-identical (`diff -u` returns 0).
- Keep the note concise (3–6 lines) and factual.

### Key Constraints
- Do NOT touch `.claude/commands/sdd-task.md`; note in the Completion Note that host closeout runs `parrot sdd install` to sync `.claude/commands/sdd-task.md` from `_assets/claude/commands/sdd-task.md`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the `<NNN>` placeholder note under `## Files to Create / Modify` in `sdd/templates/task.md` and copy identically to `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` — *why*: documents the token right where task files declare target paths.
2. Add the `<NNN>` placeholder note in `.agents/skills/sdd-task/SKILL.md`, `.agent/workflows/sdd-task.md`, and their `_assets/` mirrors plus `_assets/claude/commands/sdd-task.md` — *why*: ensures every host variant of `/sdd-task` emits valid `<NNN>` declarations and serializes same-directory migrations.
3. Verify byte parity between each non-protected file and its `_assets/` copy and run the validation command — *why*: prevents asset drift.

### `sdd/templates/task.md` & `_assets/sdd/sdd_templates/task.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '## Files to Create / Modify' sdd/templates/task.md) -->
<!-- AFTER the table under `## Files to Create / Modify` (verified: task.md:35): -->
<!-- FILL IN: 3-4 line note documenting `<NNN>` in CREATE file names (ASCII digits, 1-to-1, exact wins, no dir/<NNN> or globs, serialize parallel tasks sharing a migration directory) — bounded by AC 15. -->
```
**Why**: Task authors and agents reading `sdd/templates/task.md` immediately see the exact `<NNN>` rules.

### `.agents/skills/sdd-task/SKILL.md`, `.agent/workflows/sdd-task.md`, & `_assets/` mirrors (MODIFY)
```markdown
<!-- occurrences: 1 each (verified: SKILL.md:155, workflows/sdd-task.md:270, _assets/claude/commands/sdd-task.md:274) -->
<!-- FILL IN: add a short `<NNN>` migration placeholder bullet/note matching the task.md rules and noting `parallel-placeholder-collision` — bounded by AC 15. -->
```
**Why**: Keeps all `/sdd-task` variants and packaged assets aligned without touching host-protected `.claude/`.

### FILL IN checklist
- [ ] `sdd/templates/task.md` & `_assets/sdd/sdd_templates/task.md` — add `<NNN>` placeholder note (byte-identical); bounded by AC 15
- [ ] `.agents/skills/sdd-task/SKILL.md` & `_assets/agents/skills/sdd-task/SKILL.md` — add `<NNN>` note (byte-identical); bounded by AC 15
- [ ] `.agent/workflows/sdd-task.md`, `_assets/agent/workflows/sdd-task.md`, & `_assets/claude/commands/sdd-task.md` — add `<NNN>` note; bounded by AC 15

---

## Acceptance Criteria

- [ ] AC 15: `sdd/templates/task.md`, `.agents/skills/sdd-task/SKILL.md`, `.agent/workflows/sdd-task.md`, and all four packaged `_assets/` copies document `<NNN>` rules accurately.
- [ ] Each non-protected file is byte-identical to its packaged `_assets/` mirror.
- [ ] `.claude/commands/sdd-task.md` is untouched by this task.
- [ ] Validation command passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_optional_command_refs.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`feat-FEAT-1085-fixgroup-7f66aefbd89a`).
2. Apply the documentation updates to the 7 listed files (do not modify `.claude/commands/sdd-task.md`).
3. Confirm byte-parity (`diff -u`) between each repo file and its `_assets/` copy and run `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_optional_command_refs.py -q`.
4. Commit only the seven listed files.

---

## Completion Note

Implemented by the orchestrator (sequential-loop route) after two confirmed empty deliveries: both codex seats
(gpt-5.6-terra, gpt-5.6-sol) had `.agents/` mounted read-only.

- Added the `<NNN>` rules to the task template and the five `/sdd-task` instruction copies; non-protected mirrors are byte-identical.
- `pytest packages/ai-parrot/tests/sdd/test_optional_command_refs.py`: 39 passed.
- Host step pending: `.claude/commands/sdd-task.md` still differs from the packaged copy, so
  `scripts/sdd/check_asset_sync.py` reports `diverged` until it is synced from the host (`parrot sdd install`).
- Reuse Assessment | `<NNN>` guidance | existing template and `/sdd-task` sections | mirror drift
- Decision | R6 | task anchors | edit at existing sites
- Close | omitted: `.claude/` command | unverified: none | risk: asset-sync check red until the host sync
