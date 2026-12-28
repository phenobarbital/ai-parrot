# TASK-6661: Align autopilot credentials, conditional QA and local reports

**Feature**: FEAT-1054 — Portable Jira and QA instructions for SDD agents
**Spec**: `sdd/specs/agents-sdd-autopilot-fixes.spec.md`
**Status**: done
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

**Completed (2026-12-19, host session — Claude Opus 5.5).** The sdd-worker's coder engine had refused this task
(`complexity_contract_invalid`: `.claude/agents/sdd-{autopilot,qa}.md` are protected), so the host applied it as spec
§2 requires. The protected files were edited with literal, reviewable edits; nothing bypassed the check.

- `sdd-autopilot` (both hosts): the ticket fetch and the Jira-comment example use `JIRA_INSTANCE` / `JIRA_USERNAME` /
  `JIRA_API_TOKEN` (was `JIRA_SERVER_URL` / `JIRA_TOKEN`), with a "never print the token" note. The fixed
  `customfield_10021 // 10022 // 10035` lookup is replaced by an explicit `AC_FIELD` (null → description). The OAuth
  sample spec is labelled as sample-feature content and no longer names `OAUTH_*` / `JIRA_OAUTH_*` settings.
  Stage 3 (first run and retry) and the embedded qa-runner sketch lint only configured tools and report the rest as
  "skipped (not configured)"; a configured check that fails or cannot run gives FAIL. The Gate System section says
  `.autopilot/` is local output and tells other repositories to ignore it. Report fields and stage verdicts unchanged.
- `sdd-qa` (both hosts): step 3 runs the brief's `lint_command` when present, else only configured ruff/mypy;
  unconfigured tools are added to `lint_output` as `<tool>: skipped (not configured)`; a brief-named or configured
  check that fails or cannot run sets `lint_passed=False`. QAReport JSON shape unchanged.
- `.gitignore`: `/.autopilot/` added just above the `# >>> parrot sdd (managed) >>>` block. Before this only
  `.autopilot/*.log` was ignored (by the generic `*.log` rule); `qa-report.md`, `review-report.md` and
  `state.json` were not.
- Packaged copies regenerated with `scripts/sdd/check_asset_sync.py --write`; only the 4 declared mirrors changed.

Prior behaviour, verified and not edited: Google dispatch (issue:51777bebaa31), per-feature spec lookup
(issue:81de8a60912a) and failed-review reporting (issue:d52869c7724c) are covered by the existing
`test_agy_agents.py` and `test_optional_command_refs.py` tests (Stage 5 run with two specs and a stub CLI, both exit
codes), which pass unchanged.

Tests (`test_agy_agents.py`): `test_portable_autopilot_qa` (4 agents: packaged == source, no non-standard Jira name or
field ID, standard credentials present, the skipped-lint rule in both QA runs, `/.autopilot/` guidance) and
`test_autopilot_reports_are_git_ignored` (`git check-ignore --no-index` for a log, two reports and `state.json`).
Before the edits 7 of these failed; the log case already passed through `*.log`.

Evidence at code commit 66d83d9: contract set + `test_check_asset_sync.py` + `test_subagent_defs.py` 204 passed;
`parrot sdd lint check`/`apply` clean on all 10 paths.

**Not covered, outside this task's files:** in the dev loop, `QANode` (`parrot/flows/dev_loop/nodes/qa.py`) always
sends a `lint_command`, defaulting to `_DEFAULT_LINT_COMMAND = "ruff check . && mypy --no-incremental"`. sdd-qa now
honours that explicit command, so a repository without ruff/mypy configuration still fails dev-loop QA unless the
command is configured. Fixing it needs a change to `qa.py`'s default, which this task does not own.
