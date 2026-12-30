# TASK-6900: Register the privacy command and wheel scenario

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6899
**Assigned-to**: unassigned

## Context

The guard must be callable from the installed SDD wheel without depending on repository scripts.

## Scope

**Ladder**: R7 · reuses `load_secrets` and `published_lines` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82` and `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:130`. Does NOT Exist `check_sdd_privacy` (query: `git grep -n check_sdd_privacy -- packages scripts .github`) · est. ~190 LOC

- Insert the closeout verb beside check-secrets.
- Register the wheel-only dispatch scenario.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Insert the closeout verb beside check-secrets |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Register the wheel-only dispatch scenario |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/cli.py:299` — `VERBS`
- `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:448` — `SCENARIOS`
- `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:387` — `class Scenario`
- `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:825` — `def test_install_then_every_documented_helper_invocation(managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path], tmp_path: Path) -> None`

### Does NOT Exist

- No separate Click command or repository shim is needed.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#SCENARIOS",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#Scenario",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#test_install_then_every_documented_helper_invocation"
  ]
}
```

## Implementation Notes

TASK-6899 creates check_sdd_privacy.main for registry dispatch.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Register the module in the closeout verb table to keep normal command dispatch.
2. Add a Scenario using a temporary clean clone and valid base for any documented placeholder.
3. Exercise installed helper dispatch and both flag forms with synthetic inputs. Confirm exit propagation and no traceback.

### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/cli.py:392 · occurrences: 1 (grep -Fc)
# Anchor: "check-secrets": ("check_secret_leaks", (), "Block a push that would publish a value from env/."),
"check-privacy": ("check_sdd_privacy", (), "Check private paths and sensitive SDD additions."),
```

**Why** — The guard must be callable from the installed SDD wheel without depending on repository scripts.

### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:448 · occurrences: 1 (grep -Fc)
# Anchor: SCENARIOS: dict[str, Scenario] = {
# Inside SCENARIOS
    "check_sdd_privacy": Scenario(placeholders={"<ref>": "HEAD"}),
# FILL IN: AC12 confirm the documented invocations use a seeded HEAD and controlled env.
```

**Why** — The guard must be callable from the installed SDD wheel without depending on repository scripts.

### FILL IN checklist

- [ ] `test_wheel_only_foreign_repo.py` — Register the wheel-only dispatch scenario. Check AC7, AC12, AC17 as applicable.

## Acceptance Criteria

Covers: AC7, AC12, AC17

- [ ] The installed closeout check-privacy verb delegates staged and base requests to the new module.
- [ ] The foreign-repo scenario accepts a valid invocation without source-checkout imports.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation -q`

## Test Specification

Exercise installed helper dispatch and both flag forms with synthetic inputs. Confirm exit propagation and no traceback. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6900
- Feature: private-sdd-research
- Implementation SHA: 2cab71aad40f7f54036fa68a71abbc4f8fa4f7c7
- Closed at (UTC): 2026-12-30T02:30:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: prerequisite=unsandboxed host (worktree push-protection and base sync); packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_installed_hook_denies_shared_environment_write :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: prerequisite=host shell without sandbox launch markers |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 463s · Tokens: n/a |
