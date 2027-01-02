# TASK-6984: Synchronize standing protection in coder instructions

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6982
**Assigned-to**: unassigned

## Context

§3 M11 · Protect `sdd/standing/`. All four host and package copies must state the same prohibition.

TASK-6982 supplies the protected prefix set enforced by is_protected_sdd_path. Host-only protected agent definitions and the shared _assets regeneration step require exclusive execution.

## Scope

**Ladder**: R7 · reuses `refuse_protected_write` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:27`, `_dirty_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4786`. Does NOT Exist `STANDING_PREFIX` (query: `rg STANDING_PREFIX packages/ai-parrot/src/parrot/flows/dev_loop`) · est. ~45 LOC

- Verify both host-applied sources and regenerate the two packaged twins.
- Keep the host-only edits outside the delegated write set.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` | MODIFY | Refresh packaged twin |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md` | MODIFY | Refresh packaged twin |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

No new imports. Use the existing file context and the listed commands.

### Existing Signatures to Use

No existing Python declaration needs an edit. Use the §3 interfaces and the dependencies listed above.

### Does NOT Exist

- The packaged twins are generated. No manifest entry needs changing when only instruction contents change.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Run exclusively. Host-only protected agent definitions and the shared _assets regeneration step require exclusive execution.

## Implementation Blueprint

### Steps (in order)

1. The host applies and records both protected source edits in the feature checkout before dispatch. The coder only verifies the source edits. If absent, report the missing host prerequisite and leave both sources untouched. Preserve each host’s formatting and the existing exception for ordinary declared SDD docs.
2. Run python scripts/sdd/check_asset_sync.py --write from the host. Inspect generated changes, verify only the two packaged twins changed after the host prerequisites and check cardinal rule 6 plus all three later mentions in each.

### Host prerequisite — `.claude/agents/sdd-coder.md` (verify only)

- `.claude/agents/sdd-coder.md:77` · occurrences: 1 (verified with `grep -Fc` for ``6. **YOU NEVER TOUCH `sdd/tasks/` OR `sdd/ledger/`.**``).

```markdown
6. **YOU NEVER TOUCH `sdd/tasks/`, `sdd/ledger/` OR `sdd/standing/`.**
FILL IN: preserve the surrounding prose and extend the three later prefix pairs at lines 200, 224, 239.
```

**Why** — All four host and package copies must state the same prohibition.

### Host prerequisite — `.agents/agents/sdd-coder/agent.md` (verify only)

- `.agents/agents/sdd-coder/agent.md:49` · occurrences: 1 (verified with `grep -Fc` for ``6. **YOU NEVER TOUCH `sdd/tasks/` OR `sdd/ledger/`.**``).

```markdown
6. **YOU NEVER TOUCH `sdd/tasks/`, `sdd/ledger/` OR `sdd/standing/`.**
FILL IN: preserve the surrounding prose and extend the three later prefix pairs at lines 136, 158, 172.
```

**Why** — All four host and package copies must state the same prohibition.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md:77` · occurrences: 1 (verified with `grep -Fc` for ``6. **YOU NEVER TOUCH `sdd/tasks/` OR `sdd/ledger/`.**``).

```markdown
# Regenerate with python scripts/sdd/check_asset_sync.py --write and verify byte parity.
6. **YOU NEVER TOUCH `sdd/tasks/`, `sdd/ledger/` OR `sdd/standing/`.**
FILL IN: preserve the surrounding prose and extend the three later prefix pairs at lines 200, 224, 239.
```

**Why** — All four host and package copies must state the same prohibition.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md:49` · occurrences: 1 (verified with `grep -Fc` for ``6. **YOU NEVER TOUCH `sdd/tasks/` OR `sdd/ledger/`.**``).

```markdown
# Regenerate with python scripts/sdd/check_asset_sync.py --write and verify byte parity.
6. **YOU NEVER TOUCH `sdd/tasks/`, `sdd/ledger/` OR `sdd/standing/`.**
FILL IN: preserve the surrounding prose and extend the three later prefix pairs at lines 136, 158, 172.
```

**Why** — All four host and package copies must state the same prohibition.

### FILL IN checklist

- [ ] Record the host commit and evidence of the four standing references in each source. Compare each packaged twin byte-for-byte against its host source.

- [ ] `sdd-coder.md` — Update cardinal rule 6 and all three later mentions. Follow M11 and the criteria below.
- [ ] `agent.md` — Update cardinal rule 6 and all three later mentions. Follow M11 and the criteria below.
- [ ] `sdd-coder.md` — Refresh packaged twin. Follow M11 and the criteria below.
- [ ] `agent.md` — Refresh packaged twin. Follow M11 and the criteria below.

## Acceptance Criteria

Covers: AC27

- [ ] Cardinal rule 6 and all three later references in each source and packaged twin include sdd/standing/. The asset sync check passes.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_asset_sync.py::test_repo_assets_in_sync -q`

## Test Specification

Run python scripts/sdd/check_asset_sync.py --write from the host. Inspect generated changes, verify only the two packaged twins changed after the host prerequisites and check cardinal rule 6 plus all three later mentions in each.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6984
- Feature: memory-design-standing
- Implementation SHA: 1a4fa1d1c19483bc0ac58977bb391410b0cc69ea
- Closed at (UTC): 2027-01-01T02:06:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Implemented on the host by Jesus Lara (1a4fa1d1c1; sources 831cb46732, 7b6b53b094). Coder attempts delivered no change: gpt-6.1-terra 75s, gpt-6.2-sol 118s · Backend: codex · Tokens: n/a |
