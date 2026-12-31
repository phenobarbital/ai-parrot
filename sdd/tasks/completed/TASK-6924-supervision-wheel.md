# TASK-6924: Exercise installed supervision commands in the foreign wheel test

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6923
**Assigned-to**: unassigned

## Context

§4 needs a scenario for the helper module in the foreign repository. Only the installed text exercises the wheel's real command surface.

## Scope

**Ladder**: R7 · reuses `discover_worktree_reports` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311`; `DESKTOP_KEYS` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21`. Nothing lists workers across repositories with their activity, or suspends: Does NOT Exist `parrot.sdd.scripts.supervision` (query: `ls packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`) · est. ~550 LOC

- Register one guarded supervision scenario in SCENARIOS.

**NOT in scope**: Changes to shared fixtures, the allowlist, command parsing, CLI or production modules.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Register one guarded supervision scenario in SCENARIOS. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No imports. Reuse Scenario and _ANY_CLEAN in the test module.

### Existing Signatures to Use

- `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:387–411` defines `Scenario` with `env: dict[str, str]` and `expect_exit: tuple[int, ...]`. `_ANY_CLEAN = (0, 1, 2)` allows success, operational failure or refusal.
- `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:58,711,766,784,825` confines tools to git, bash, sh and jq, sets a temporary HOME, collects installed examples and strips optional groups. The test rejects unmapped helpers and tracebacks.

### Does NOT Exist

- No existing supervision scenario or per-verb scenario map exists. The isolated tool directory has no tmux or systemctl.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#SCENARIOS",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#Scenario",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#_ANY_CLEAN",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#TOOL_ALLOWLIST",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#_env",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#_collect_invocations",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#_argv_for",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#test_install_then_every_documented_helper_invocation",
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS"
  ]
}
```

## Implementation Notes

TASK-6923 creates the packaged command text and manifest that _collect_invocations scans after installation.

## Implementation Blueprint

### Steps (in order)

1. Add one scenario keyed by the module name so all installed verb prefixes are resolved through VERBS.
2. Keep the scrubbed PATH and temporary HOME, clear inherited state home and set the worker marker so even a fully equipped host refuses arm. Verify controlled exits and absence of tracebacks without invoking live services.

### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)

```python
# AFTER `SCENARIOS: dict[str, Scenario] = {` (packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:448, occurrences: 1 by `grep -Fxc`)
    "supervision": Scenario(
        env={"PARROT_SDD_SANDBOX_MODE": "required", "XDG_STATE_HOME": ""},
        expect_exit=_ANY_CLEAN,
    ),
```

**Why** — The fixture may receive a controlled refusal for arm or an unverifiable status without tmux. The marker prevents a real launch.

### FILL IN checklist

- [ ] Confirm installed text exercises arm, status and cancel and leaves no state outside the temporary home. Verify that an empty XDG_STATE_HOME resolves to the private HOME fallback.

## Acceptance Criteria

Covers: AC3, AC19, AC20

- [ ] The collector finds the shipped supervision verbs and resolves their module scenario.
- [ ] The wheel test runs with no traceback, missing helper, unresolved placeholder, host interaction or new allowlisted tools.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation -q`

## Test Specification

Use the existing foreign repository test. Check collected prefixes and inspect the scrubbed PATH and worker marker. Successful arming is never expected in this scenario.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6924
- Feature: sdd-supervision
- Implementation SHA: 674b3d1e2dfe78060bacfeedd0e6628fa3c51271
- Closed at (UTC): 2026-12-31T03:00:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | test_wheel_only_foreign_repo.py (test_install_then_every_documented_helper_invocation, test_installed_hook_denies_shared_environment_write) :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q :: prerequisite=host execution outside the worker sandbox |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 484s · Tokens: unknown |

**Host verification (2026-12-31)**: the owner ran `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q` outside the sandbox from this worktree: 8 passed. This clears the deferred check above.
