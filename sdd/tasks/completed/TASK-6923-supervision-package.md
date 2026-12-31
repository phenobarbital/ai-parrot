# TASK-6923: Package command assets and verify host installation

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6921, TASK-6922
**Assigned-to**: unassigned

## Context

M3 bundles all three tracked sources in one generator pass. The installer fixture must match the shipped target set.

## Scope

**Ladder**: R7 · reuses layout of `/remove-worktree` — verified: `.claude/commands/remove-worktree.md:1`. Does NOT Exist `.claude/commands/sdd-supervision.md` (query: `ls .claude/commands/sdd-supervision.md`) · est. ~90 LOC

- Generate the shipped copy of `.claude/commands/sdd-supervision.md`.
- Generate the shipped copy of `.agent/workflows/sdd-supervision.md`.
- Generate the shipped copy of `.agents/skills/sdd-supervision/SKILL.md`.
- Regenerate the sorted manifest for all three new targets.
- Insert the three new paths in sorted fixture order.

**NOT in scope**: New globs, authoring commands, changes to generator code or changes to workflow tables.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-supervision.md` | CREATE | Generate the shipped copy of `.claude/commands/sdd-supervision.md`. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-supervision.md` | CREATE | Generate the shipped copy of `.agent/workflows/sdd-supervision.md`. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-supervision/SKILL.md` | CREATE | Generate the shipped copy of `.agents/skills/sdd-supervision/SKILL.md`. |
| `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` | MODIFY | Regenerate the sorted manifest for all three new targets. |
| `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json` | MODIFY | Insert the three new paths in sorted fixture order. |
| `tests/sdd_scripts/test_check_asset_sync.py` | MODIFY | Raise the pinned target count from 96 to 99 and note FEAT-1097 (+3) in its comment (spec v0.3). |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | `test_packaged_skills_match_repo` only: resolve paths from the repository root (spec v0.3). |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Invoke the existing asset script from the worktree root.

### Existing Signatures to Use

- `scripts/sdd/check_asset_sync.py:153` defines `expected_entries(root: Path) -> list[AssetEntry]` over tracked files from `git ls-files`.
- `scripts/sdd/check_asset_sync.py:182,188,283` define `build_manifest(entries: list[AssetEntry]) -> str`, `packaged_bytes(data: bytes) -> bytes` and `write_assets(root: Path, assets_dir: Path) -> list[AssetEntry]`. Generation rewrites the shared tree.
- `packages/ai-parrot/tests/sdd/test_installer.py:114,695,724,733` exercises installation, linked files, host headers and packaged skill parity.

### Does NOT Exist

- There is no separate supervision packaging rule. The sdd-* globs already include each source.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-supervision.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-supervision.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-supervision/SKILL.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/manifest.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/fixtures/asset_targets.json",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_check_asset_sync.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_installer.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:scripts/sdd/check_asset_sync.py#expected_entries",
    "sym:scripts/sdd/check_asset_sync.py#build_manifest",
    "sym:scripts/sdd/check_asset_sync.py#packaged_bytes",
    "sym:scripts/sdd/check_asset_sync.py#write_assets",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#test_sdd_install_into_empty_repo",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#test_non_claude_host_skills_have_every_file_they_read",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#test_shared_skill_headers_name_both_host_contracts",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#test_packaged_skills_match_repo"
  ]
}
```

## Implementation Notes

TASK-6921 verifies the tracked Claude source and creates the Antigravity workflow. TASK-6922 supplies the shared SKILL.md. Exclusive because check_asset_sync.py --write rewrites the entire shared _assets directory.

## Implementation Blueprint

### Steps (in order)

1. Confirm all three sources are tracked and check for unrelated asset edits before regeneration. The generator enumerates the Git index and prunes unexpected files.
2. Insert the fixture rows and run `python scripts/sdd/check_asset_sync.py --write` once to produce every output below. Keep the fixture sorted and never hand-edit generated files.
3. Run `python scripts/sdd/check_asset_sync.py --check` and inspect the diff so no unrelated output is included. Check the installed skill, invocation guard and both host links.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-supervision.md` (CREATE)

```bash
# Generated output only. Run once for the complete batch.
python scripts/sdd/check_asset_sync.py --write
cmp .claude/commands/sdd-supervision.md packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-supervision.md
```

**Why** — The tracked Markdown source owns all bytes in this generated file.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-supervision.md` (CREATE)

```bash
# Generated output only. Run once for the complete batch.
python scripts/sdd/check_asset_sync.py --write
cmp .agent/workflows/sdd-supervision.md packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-supervision.md
```

**Why** — The tracked Markdown source owns all bytes in this generated file.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-supervision/SKILL.md` (CREATE)

```bash
# Generated output only. Run once for the complete batch.
python scripts/sdd/check_asset_sync.py --write
cmp .agents/skills/sdd-supervision/SKILL.md packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-supervision/SKILL.md
```

**Why** — The tracked Markdown source owns all bytes in this generated file.

### `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` (MODIFY)

```bash
# Existing reference `      "source": "claude/commands/remove-worktree.md",` (packages/ai-parrot/src/parrot/sdd/_assets/manifest.json:392, occurrences: 1 by `grep -Fxc`)
# Generator owns placement. Run once together with the copies.
python scripts/sdd/check_asset_sync.py --write
```

**Why** — The generator resolves host membership and sorted target order.

### `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json` (MODIFY)

```text
# AFTER `  ".claude/commands/sdd-status.md",` (packages/ai-parrot/tests/sdd/fixtures/asset_targets.json:70, occurrences: 1 by `grep -Fxc`)
  ".claude/commands/sdd-supervision.md",
# AFTER `  ".agent/workflows/sdd-status.md",` (packages/ai-parrot/tests/sdd/fixtures/asset_targets.json:14, occurrences: 1 by `grep -Fxc`)
  ".agent/workflows/sdd-supervision.md",
# AFTER `  ".agents/skills/sdd-status/SKILL.md",` (packages/ai-parrot/tests/sdd/fixtures/asset_targets.json:42, occurrences: 1 by `grep -Fxc`)
  ".agents/skills/sdd-supervision/SKILL.md",
```

**Why** — The independent fixture detects missing installation targets. Insert only the quoted JSON rows.

### FILL IN checklist

- [ ] Verify manifest membership for Claude command on all hosts, shared skill on Codex and Google and workflow on Google.
- [ ] Verify installation accepts the explicit invocation guard and the copies retain the safe command text.

## Current Work: two test-only fixes (spec v0.3, approved by the owner 2026-12-31)

The generated copies, manifest and fixture already exist in this worktree when recovered; verify them, then:

1. `tests/sdd_scripts/test_check_asset_sync.py`, `test_no_rulebook_and_no_dot_rules_ship`: 96 becomes 99;
   extend the trailing comment with "FEAT-1097 sdd-supervision command, workflow and skill (+3)". Change nothing else.
2. `packages/ai-parrot/tests/sdd/test_installer.py`, `test_packaged_skills_match_repo` only: build the repo and
   asset paths from the repository root derived from `__file__`, not from the working directory. Under pytest in a
   worktree the working directory is the primary checkout (issue:75b58e4dc9af). Also resolve `load_manifest()`
   only as it is today. Do not touch other tests in the module.

## Acceptance Criteria

Covers: AC16, AC17, AC19, AC20

- [ ] All three copies match tracked inputs and the fixture lists each target exactly once.
- [ ] Asset sync, installer and publication checks pass without changing other assets or executing a power command.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py -q`

## Test Specification

Verify the three paths from the fixture in fresh host installs. Compare the shared skill bytes and check both fragment links. Review Claude frontmatter for the explicit invocation guard.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6923
- Feature: sdd-supervision
- Implementation SHA: 8db1bb4cded17d56d709af84414e44de949b6931
- Closed at (UTC): 2026-12-31T02:35:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna (attempts 1-2 gpt-6.1-terra) · Backend: codex · Model: gpt-5.6-luna · Attempts: 3 · Duration: 470s · Tokens: unknown · Spec v0.3 test edits approved by the owner |
