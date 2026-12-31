# TASK-6925: List supervision in both workflow command tables

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6923
**Assigned-to**: unassigned

## Context

M4 updates both command listings and the packaged workflow declared in §3 and §6. The generator serializes paths and hosts, so an edit to existing Markdown alone leaves manifest membership unchanged.

## Scope

**Ladder**: R7 · reuses commands table — verified: `docs/sdd/WORKFLOW.md:190` · est. ~70 LOC

- Add the operator-facing row to the two-column command table.
- Add the command and skill to the cross-host workflow table.
- Regenerate the packaged workflow from the tracked source.

**NOT in scope**: Wiki content, changes to command semantics or new manifest targets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `docs/sdd/WORKFLOW.md` | MODIFY | Add the operator-facing row to the two-column command table. |
| `sdd/WORKFLOW.md` | MODIFY | Add the command and skill to the cross-host workflow table. |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` | MODIFY | Regenerate the packaged workflow from the tracked source. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No imports. Use the existing asset generator.

### Existing Signatures to Use

- `scripts/sdd/check_asset_sync.py:153` defines `expected_entries(root: Path) -> list[AssetEntry]` over tracked files from `git ls-files`.
- `scripts/sdd/check_asset_sync.py:182,188,283` define `build_manifest(entries: list[AssetEntry]) -> str`, `packaged_bytes(data: bytes) -> bytes` and `write_assets(root: Path, assets_dir: Path) -> list[AssetEntry]`. Generation rewrites the shared tree.
- `docs/sdd/WORKFLOW.md:190` has two columns. `sdd/WORKFLOW.md:462` and its packaged counterpart have three columns including the shared skill.

### Does NOT Exist

- No supervision row exists. There is no separate generator for the packaged workflow.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "docs/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:scripts/sdd/check_asset_sync.py#expected_entries",
    "sym:scripts/sdd/check_asset_sync.py#build_manifest",
    "sym:scripts/sdd/check_asset_sync.py#packaged_bytes",
    "sym:scripts/sdd/check_asset_sync.py#write_assets"
  ]
}
```

## Implementation Notes

TASK-6923 provides the shipped command and updated manifest. Exclusive because check_asset_sync.py --write rewrites shared _assets, including that manifest.

## Implementation Blueprint

### Steps (in order)

1. Add one row using the column layout of each table so operators can locate the command on all hosts.
2. Run the shared generator once after the shipped commands exist. Compare the packaged workflow and check that the manifest is unchanged so unrelated assets remain out of scope.

### `docs/sdd/WORKFLOW.md` (MODIFY)

```text
AFTER `| `/remove-worktree` | Safely remove stale or finished worktrees |` (docs/sdd/WORKFLOW.md:190, occurrences: 1 by `grep -Fxc`)
| `/sdd-supervision` | Arm, inspect or cancel host suspension after all SDD workers are quiet |
```

**Why** — Keep the local command list discoverable.

### `sdd/WORKFLOW.md` (MODIFY)

```text
AFTER `| `/sdd-status` | `sdd-status` | Show task index status board across all per-spec indexes |` (sdd/WORKFLOW.md:462, occurrences: 1 by `grep -Fxc`)
| `/sdd-supervision` | `sdd-supervision` | Arm, inspect or cancel host suspension after all SDD workers are quiet |
```

**Why** — These columns associate the slash command with its shared skill.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` (MODIFY)

```bash
# Existing reference `| `/sdd-status` | `sdd-status` | Show task index status board across all per-spec indexes |` (packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md:462, occurrences: 1 by `grep -Fxc`)
python scripts/sdd/check_asset_sync.py --write
cmp sdd/WORKFLOW.md packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md
python scripts/sdd/check_asset_sync.py --check
```

**Why** — The generator owns the packaged copy. Do not edit it manually.

### FILL IN checklist

- [ ] Compare row counts and table column counts. Verify no unrelated generated diff.

## Acceptance Criteria

Covers: AC16, AC18, AC19

- [ ] Both source tables list the new command exactly once in the proper format.
- [ ] The packaged workflow matches its source and asset sync passes with no other changes.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_asset_sync.py::test_repo_assets_in_sync -q`
- `pytest packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py -q`

## Test Specification

Check both tables in rendered Markdown. Compare the tracked source with the regenerated file and run the publication audit and sync test.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6925
- Feature: sdd-supervision
- Implementation SHA: 5fe8211b451a8bc97af98a7005d93f15ee08c432
- Closed at (UTC): 2026-12-31T02:40:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 217s · Tokens: unknown |
