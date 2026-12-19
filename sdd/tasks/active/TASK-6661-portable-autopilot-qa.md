# TASK-6661: Align autopilot credentials, conditional QA and local reports

**Feature**: FEAT-1054 — Portable Jira and QA instructions for SDD agents
**Spec**: `sdd/specs/agents-sdd-autopilot-fixes.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0fde5329542d`
**Discovered-from**: `issue:51777bebaa31`
**Discovered-from**: `issue:81de8a60912a`
**Discovered-from**: `issue:d52869c7724c`
**Discovered-from**: `issue:de7eb551df31`
**Discovered-from**: `issue:fdbfee7bb20e`

## Context

- sdd-autopilot uses JIRA_SERVER_URL/JIRA_TOKEN/OAUTH_* while every other SDD asset uses JIRA_INSTANCE/JIRA_USERNAME/JIRA_API_TOKEN
- Google-host sdd-autopilot runs `claude --agent sdd-worker|code-reviewer|qa-runner`, agents installed only for the claude host
- sdd-autopilot JIRA_KEY extraction breaks when sdd/specs holds more than one spec
- sdd-autopilot reports PR review as passed even when /pr-review fails
- sdd-qa and sdd-autopilot require both ruff and mypy to pass, even in repositories that configure neither
- .autopilot/ (sdd-autopilot reports) is not git-ignored, even in ai-parrot
Google dispatch and Stage 5 already pass on dev. Preserve e0969f3bf4 and 5a0ec80ed6.

## Scope

Align autopilot credentials, conditional QA and local reports across source and packaged copies. Respect protected paths and request host application for blocked configuration.
No live Jira operations, changes to installer logic, dependencies or config schema.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-autopilot.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-autopilot.md` | MODIFY | Packaged mirror |
| `.claude/agents/sdd-qa.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-qa.md` | MODIFY | Packaged mirror |
| `.agents/agents/sdd-autopilot/agent.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-autopilot/agent.md` | MODIFY | Packaged mirror |
| `.agents/agents/sdd-qa/agent.md` | MODIFY | Portable host instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-qa/agent.md` | MODIFY | Packaged mirror |
| `.gitignore` | MODIFY | Local reports |
| `packages/ai-parrot/tests/sdd/test_agy_agents.py` | MODIFY | Regression coverage |

## Codebase Contract

### Verified Imports

Existing test imports include from pathlib import Path, import subprocess and import pytest. No new imports.

### Existing Signatures to Use

Append tests after `def test_packaged_google_autopilot_matches_source() -> None:`. Use the verified asset anchors below.

### Does NOT Exist

JiraSyncSettings has no component or acceptance-field setting. Do not invent config keys.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/agents/sdd-autopilot.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-autopilot.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/agents/sdd-qa.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-qa.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-autopilot/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-autopilot/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-qa/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-qa/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".gitignore",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_agy_agents.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_agy_agents.py#test_packaged_google_autopilot_matches_source"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add regression assertions before editing the instructions to expose existing defaults.
2. Apply the source changes below and synchronize only their declared mirrors to avoid unrelated asset drift.
3. Run focused tests and check the diff. Report protected paths to the host without bypassing restrictions.

### `.claude/agents/sdd-autopilot.md` (MODIFY)

```text
$JIRA_USERNAME:$JIRA_TOKEN
```

2 occurrence(s), lines 102, 800. Use JIRA_INSTANCE, JIRA_USERNAME and JIRA_API_TOKEN for reads, comments and examples. Remove OAuth prerequisites and fixed custom fields. Use description fallback. Require only configured lint on initial and retry paths. Document local ignored reports. Preserve host dispatch and Stage 5.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-autopilot.md` (MODIFY)

```text
$JIRA_USERNAME:$JIRA_TOKEN
```

2 occurrence(s), lines 102, 800. Mirror .claude/agents/sdd-autopilot.md byte for byte after editing to keep installed instructions consistent.

### `.claude/agents/sdd-qa.md` (MODIFY)

```text
3. Run lint:
```

1 occurrence(s), lines 57. Honor explicit lint instructions first, otherwise use configured tools only. Mark absent checks skipped in lint_output, fail configured missing or failing tools. Keep existing JSON shape.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-qa.md` (MODIFY)

```text
3. Run lint:
```

1 occurrence(s), lines 57. Mirror .claude/agents/sdd-qa.md byte for byte after editing to keep installed instructions consistent.

### `.agents/agents/sdd-autopilot/agent.md` (MODIFY)

```text
$JIRA_USERNAME:$JIRA_TOKEN
```

2 occurrence(s), lines 111, 805. Use JIRA_INSTANCE, JIRA_USERNAME and JIRA_API_TOKEN for reads, comments and examples. Remove OAuth prerequisites and fixed custom fields. Use description fallback. Require only configured lint on initial and retry paths. Document local ignored reports. Preserve host dispatch and Stage 5.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-autopilot/agent.md` (MODIFY)

```text
$JIRA_USERNAME:$JIRA_TOKEN
```

2 occurrence(s), lines 111, 805. Mirror .agents/agents/sdd-autopilot/agent.md byte for byte after editing to keep installed instructions consistent.

### `.agents/agents/sdd-qa/agent.md` (MODIFY)

```text
3. Run lint:
```

1 occurrence(s), lines 41. Honor explicit lint instructions first, otherwise use configured tools only. Mark absent checks skipped in lint_output, fail configured missing or failing tools. Keep existing JSON shape.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-qa/agent.md` (MODIFY)

```text
3. Run lint:
```

1 occurrence(s), lines 41. Mirror .agents/agents/sdd-qa/agent.md byte for byte after editing to keep installed instructions consistent.

### `.gitignore` (MODIFY)

```text
# >>> parrot sdd (managed) >>>
```

1 occurrence(s), lines 511. Insert /.autopilot/ immediately before the managed block so regeneration retains the rule.

### `packages/ai-parrot/tests/sdd/test_agy_agents.py` (MODIFY)

```text
def test_packaged_google_autopilot_matches_source() -> None:
```

1 occurrence(s), lines 109. Append def test_portable_autopilot_qa() -> None: with a docstring and assertions on packaged text for each scenario below. Compare to source via Path. Verify ignored output using git check-ignore --no-index via subprocess.run in the repository.

### FILL IN checklist

- [ ] Cover every acceptance case with assertions or existing regression evidence.
- [ ] Check source and packaged copies for parity after edits.

## Acceptance Criteria

- [ ] Both hosts use only standard Jira credentials and explicit field mappings.
- [ ] Unconfigured lint is visibly skipped. Configured failures still block QA.
- [ ] Git ignores .autopilot/worker-output.log. Both hosts describe local output handling.
- [ ] Existing Google dispatch, multi-spec lookup and failed review tests pass. Record those as prior behavior without synthetic edits.
- [ ] Every modified template matches its packaged copy.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_agy_agents.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_optional_command_refs.py -q`

## Test Specification

Inspect packaged instructions offline. Use the existing stubbed CLI tests for review behavior. Never contact Jira.

## Completion Note

**Not implemented (2026-12-19, sdd-worker).** `coder_plan` blocked this task with `complexity_contract_invalid`
(`invalid_task_contract`): these targets are protected paths that a coder may never change. Spec §2 requires
host application; the check was not bypassed.

- `.claude/agents/sdd-autopilot.md` (packaged mirror: `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-autopilot.md`)
- `.claude/agents/sdd-qa.md` (packaged mirror: `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-qa.md`)

No other file of this task was changed either.
