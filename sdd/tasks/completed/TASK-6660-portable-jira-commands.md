# TASK-6660: Remove site defaults from Jira commands

**Feature**: FEAT-1054 — Portable Jira and QA instructions for SDD agents
**Spec**: `sdd/specs/agents-sdd-autopilot-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:760be221467e`

## Context

- Shipped Jira commands default to the ai-parrot org's project NAV, component Nav-AI and custom fields 10021/10022/10035


## Scope

Remove site defaults from Jira commands across source and packaged copies. Respect protected paths and request host application for blocked configuration.
No live Jira operations, changes to installer logic, dependencies or config schema.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-fromjira.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fromjira.md` | MODIFY | Packaged mirror |
| `.claude/commands/sdd-tojira.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-tojira.md` | MODIFY | Packaged mirror |
| `.agent/workflows/sdd-fromjira.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fromjira.md` | MODIFY | Packaged mirror |
| `.agent/workflows/sdd-tojira.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-tojira.md` | MODIFY | Packaged mirror |
| `.agents/skills/sdd-fromjira/SKILL.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fromjira/SKILL.md` | MODIFY | Packaged mirror |
| `.agents/skills/sdd-tojira/SKILL.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-tojira/SKILL.md` | MODIFY | Packaged mirror |
| `packages/ai-parrot/tests/sdd/test_optional_command_refs.py` | MODIFY | Regression coverage |

## Codebase Contract

### Verified Imports

Existing test imports include from pathlib import Path, import subprocess and import pytest. No new imports.

### Existing Signatures to Use

Append tests after `def test_pr_review_is_not_shipped() -> None:`. Use the verified asset anchors below.

### Does NOT Exist

JiraSyncSettings has no component or acceptance-field setting. Do not invent config keys.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/commands/sdd-fromjira.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fromjira.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/commands/sdd-tojira.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-tojira.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-fromjira.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fromjira.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-tojira.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-tojira.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-fromjira/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fromjira/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-tojira/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-tojira/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_optional_command_refs.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_optional_command_refs.py#test_pr_review_is_not_shipped"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add regression assertions before editing the instructions to expose existing defaults.
2. Apply the source changes below and synchronize only their declared mirrors to avoid unrelated asset drift.
3. Run focused tests and check the diff. Report protected paths to the host without bypassing restrictions.

### `.claude/commands/sdd-fromjira.md` (MODIFY)

```text
for FIELD in customfield_10021
```

1 occurrence(s), lines 99. Use explicitly supplied field IDs only in fetch, mapping and extraction. With none, read criteria from the description.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fromjira.md` (MODIFY)

```text
for FIELD in customfield_10021
```

1 occurrence(s), lines 99. Mirror .claude/commands/sdd-fromjira.md byte for byte after editing to keep installed instructions consistent.

### `.claude/commands/sdd-tojira.md` (MODIFY)

```text
- Default target:
```

1 occurrence(s), lines 36. Use --project then jira.project and stop if missing. Apply the same target to search, preview and both creation paths. Omit unspecified components and use description for unmapped criteria. Keep Story and confirmation.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-tojira.md` (MODIFY)

```text
- Default target:
```

1 occurrence(s), lines 36. Mirror .claude/commands/sdd-tojira.md byte for byte after editing to keep installed instructions consistent.

### `.agent/workflows/sdd-fromjira.md` (MODIFY)

```text
for FIELD in customfield_10021
```

1 occurrence(s), lines 99. Use explicitly supplied field IDs only in fetch, mapping and extraction. With none, read criteria from the description.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fromjira.md` (MODIFY)

```text
for FIELD in customfield_10021
```

1 occurrence(s), lines 99. Mirror .agent/workflows/sdd-fromjira.md byte for byte after editing to keep installed instructions consistent.

### `.agent/workflows/sdd-tojira.md` (MODIFY)

```text
- Default target:
```

1 occurrence(s), lines 36. Use --project then jira.project and stop if missing. Apply the same target to search, preview and both creation paths. Omit unspecified components and use description for unmapped criteria. Keep Story and confirmation.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-tojira.md` (MODIFY)

```text
- Default target:
```

1 occurrence(s), lines 36. Mirror .agent/workflows/sdd-tojira.md byte for byte after editing to keep installed instructions consistent.

### `.agents/skills/sdd-fromjira/SKILL.md` (MODIFY)

```text
without logging secrets
```

1 occurrence(s), lines 38. Document explicit field IDs and description fallback alongside the credential contract.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fromjira/SKILL.md` (MODIFY)

```text
without logging secrets
```

1 occurrence(s), lines 38. Mirror .agents/skills/sdd-fromjira/SKILL.md byte for byte after editing to keep installed instructions consistent.

### `.agents/skills/sdd-tojira/SKILL.md` (MODIFY)

```text
Default project/component/type
```

1 occurrence(s), lines 32. Match project precedence, optional components and opt-in acceptance fields in the full command.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-tojira/SKILL.md` (MODIFY)

```text
Default project/component/type
```

1 occurrence(s), lines 32. Mirror .agents/skills/sdd-tojira/SKILL.md byte for byte after editing to keep installed instructions consistent.

### `packages/ai-parrot/tests/sdd/test_optional_command_refs.py` (MODIFY)

```text
def test_pr_review_is_not_shipped() -> None:
```

1 occurrence(s), lines 97. Append def test_portable_jira_commands() -> None: with a docstring and assertions on packaged text for each scenario below. Compare to source via Path. Use _ASSETS and parameterize over both workflows and the skill summaries.

### FILL IN checklist

- [ ] Cover every acceptance case with assertions or existing regression evidence.
- [ ] Check source and packaged copies for parity after edits.

## Acceptance Criteria

- [ ] Explicit project wins over configured project. Missing both blocks creation.
- [ ] No implicit component or site-specific acceptance field remains in defaults or operational examples.
- [ ] Description fallback works without field IDs. Duplicate detection and confirmation remain mandatory.
- [ ] Every modified template matches its packaged copy.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_optional_command_refs.py -q`

## Test Specification

Inspect packaged instructions offline. Use the existing stubbed CLI tests for review behavior. Never contact Jira.

## Completion Note

**Completed (2026-12-19, host session — Claude Opus 5.5).** The sdd-worker's coder engine had refused this task
(`complexity_contract_invalid`: two targets are protected `.claude/commands/` files), so the host applied it as spec §2
requires. The protected files were edited with literal, reviewable edits; nothing bypassed the check.

- `sdd-tojira` (both host copies): project = `--project`, else `jira.project` in `sdd/config.json`; with neither,
  Step 1b (new) stops before any search, preview or create. The resolved project feeds the Feature-ID search, the
  preview, the Story and every subtask. Components only from a new `--component` flag; acceptance criteria stay in
  the description and go to a custom field only for an explicit `--ac-field` (no probing of 10021/10022/10035).
  Old Steps 1b/1c are now 1c/1d. Duplicate detection (Priority 1–4, the update/skip/create choice) and the subtask
  `Proceed? (y/N)` confirmation are unchanged.
- `sdd-fromjira` (both host copies): the fetch requests only standard fields plus `--ac-field` IDs; extraction reads
  those fields only, falling back to the description's "Acceptance Criteria" section. Examples no longer name
  `Nav-AI`.
- `.agents/skills/sdd-{fromjira,tojira}/SKILL.md`: same rules restated, invocations list the new flags.
- Packaged copies regenerated with `scripts/sdd/check_asset_sync.py --write`; only the 6 declared mirrors changed.
- No config key was added (`JiraSyncSettings` unchanged); the new inputs are command flags.

Tests (`test_optional_command_refs.py`): `test_portable_jira_commands` (no site default, gates kept, packaged ==
source, 6 assets), `test_tojira_resolves_project_or_stops` (executes the Step 1b snippet in a temp repo: explicit
wins, config fallback, missing → exit 1 with no PROJECT, explicit without config) and
`test_fromjira_reads_mapped_ac_field_or_description` (executes the extraction snippet; an unmapped site field is
ignored). The new tests failed 18/18 before the edits.

Evidence at code commit 552693c: `pytest test_optional_command_refs.py` 29 passed; contract set
(`test_agy_agents.py`, `test_optional_command_refs.py`, `test_installer.py`) plus
`tests/sdd_scripts/test_check_asset_sync.py` 182 passed; `parrot sdd lint check`/`apply` clean on all 13 paths.
