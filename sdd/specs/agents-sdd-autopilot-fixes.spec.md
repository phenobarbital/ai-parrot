---
type: feature
base_branch: dev
status: approved
projects: [ai-parrot]
tags: [sdd, jira, ledger-fix]
docs:
  policy: none
---

# Feature Specification — Portable Jira and QA instructions for SDD agents

**Feature ID**: FEAT-1054
**Status**: approved
**Date**: 2026-12-19
**Author**: agent:sdd-fix:a46b5f4a

## 1. Problem

Installed SDD instructions can target the wrong Jira project, require credentials inconsistent with the Jira commands,
and fail QA in repositories that have no lint configuration. Autopilot also writes unignored local reports.
Scope is limited to fixgroup:9626fe071b37. No external Jira calls or new dependencies.

## 2. Scope and worktree

Use a feature worktree off origin/dev. Keep changes to host instructions subject to the existing host review
and protected-path checks. If blocked, record the exact paths for host application. Never bypass the checks.
Keep source templates and their packaged counterparts under packages/ai-parrot/src/parrot/sdd/_assets in sync.

## 3. Module breakdown and interface skeletons

1. Jira commands (issue:760be221467e). Update sdd-fromjira and sdd-tojira in .claude/commands,
   .agent/workflows and .agents/skills. Resolve explicit --project first, then jira.project from sdd/config.json.
   Require a project before creating anything. Omit components unless supplied. Use only explicitly mapped
   acceptance fields, falling back to description text. Keep confirmation and duplicate detection.
2. Autopilot (issue:0fde5329542d, issue:760be221467e). Align both hosts' ticket fetches and comments with
   JIRA_INSTANCE, JIRA_USERNAME and JIRA_API_TOKEN. Remove competing OAuth examples and hardcoded field IDs.
   Do not log secrets. Preserve Google-native dispatch (issue:51777bebaa31), per-feature index lookup
   (issue:81de8a60912a) and pipeline exit handling (issue:d52869c7724c). These three behaviors already exist
   at e0969f3bf4 and 5a0ec80ed6. Verify them against packaged assets and record evidence separately.
3. QA and reports (issue:de7eb551df31, issue:fdbfee7bb20e). Update both hosts' sdd-qa and sdd-autopilot.
   Run explicit lint commands or configured tools only. Report absent configuration as skipped, preserve failure
   for configured checks that fail or cannot run. Ignore /.autopilot/ in .gitignore and describe local output
   handling for consumers. Keep existing report fields and stage verdicts.

## 4. Test specification

Extend installed-asset tests for project precedence, absent optional fields, credential consistency, conditional
lint and ignored output. Verify the affected source and wheel copies agree. Use temporary repositories and
stub commands. Check review failure with two specs and preserve the optional review skip.

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_agy_agents.py
- packages/ai-parrot/tests/sdd/test_optional_command_refs.py
- packages/ai-parrot/tests/sdd/test_installer.py
markers: none

## 5. Acceptance criteria

- [ ] No customer-specific project, component or field ID is used implicitly on either host.
- [ ] Ticket reads and writes share the three standard environment names and require no OAuth credentials.
- [ ] Google dispatch resolves installed agents. Stage 5 selects the current feature and reports failed review.
- [ ] Unconfigured lint is skipped visibly. A configured failure blocks QA.
- [ ] Git ignores local reports. Packaged assets match source and focused tests pass.

## 6. Codebase contract

JiraSyncSettings.project in packages/ai-parrot/src/parrot/sdd/config.py is a string. The model forbids extra
keys and has no acceptance-field or component setting. Use explicit input for those values. No schema change.
The agent sources are .claude/agents/sdd-{autopilot,qa}.md and .agents/agents/sdd-{autopilot,qa}/agent.md.
Preserve SPEC_FILE selection by feature_id and PIPESTATUS[0] after tee. Existing regression tests live in
test_agy_agents.py and test_optional_command_refs.py. Baseline on dev passed 26 tests.

## 7. External dependencies

None added. Do not contact Jira or create a real pull request during tests.
