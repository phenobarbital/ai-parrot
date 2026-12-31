# TASK-6902: Check published history in CI

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6900, TASK-6899
**Assigned-to**: unassigned

## Context

The lint job runs on every push and pull request to dev and main. Full checkout history is already enabled at the top of the job.

## Scope

**Ladder**: R6 · reuses `lint-and-registry` job · est. ~10 LOC

- Insert a blocking privacy step before the packaged asset check.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.github/workflows/ci.yml` | MODIFY | Insert a blocking privacy step before the packaged asset check |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

Use the exact text anchors and line numbers below. No Python API changes.

### Does NOT Exist

- No separate privacy job or checkout-based CI terms file is required. Do not configure repository secrets in this task.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".github/workflows/ci.yml",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6902",
  "spec_path": "sdd/specs/private-sdd-research.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": ".github/workflows/ci.yml",
      "action": "modify",
      "expected_sha256": "3fa663cb056d767610bb7679abb798dc4f64eedf4ba1c84702999db6c69da8da",
      "planned_changes": "Insert a blocking privacy step before the packaged asset check",
      "blocks": [
        "privacy-ci"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "privacy-ci"
  ],
  "acceptance_criteria": [
    "PR and push events use their prescribed base and full history. Both exit 1 and exit 2 fail CI.",
    "No term value enters argv or logs. Empty terms skip only term matching and no private artifact is uploaded."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/sdd/test_check_secret_leaks.py::test_leak_removed_by_a_later_commit_still_blocks",
      "-q"
    ],
    [
      "pytest",
      "packages/ai-parrot/tests/sdd/test_check_secret_leaks.py::test_leak_in_merge_resolution_blocks",
      "-q"
    ],
    [
      "pytest",
      "packages/ai-parrot/tests/sdd/test_check_secret_leaks.py::test_unknown_base_fails_closed",
      "-q"
    ]
  ]
}
```

## Implementation Notes

TASK-6900 registers parrot sdd closeout check-privacy. TASK-6899 supplies history regression tests and secret-only term selection.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Insert the step immediately before the asset check to retain the full checkout and synchronized environment.
2. Pass the base and optional terms through step-local environment variables to avoid interpolating untrusted text in shell code.
3. Check both event expressions, an empty secret, a removed violation and a missing base. Require both nonzero statuses to fail the step. The declared nodes exercise shared traversal. Also run the prerequisite guard suite for private path-only commits, history failures and removals, and inspect the CI diff for secret handling.

### `.github/workflows/ci.yml` (MODIFY)

```yaml id=privacy-ci
# .github/workflows/ci.yml:166 · occurrences: 1 (grep -Fc)
# Anchor:       - name: Check packaged SDD assets are in sync (FEAT-633)
# BEFORE the named step, at the same YAML indentation
      - name: Check published SDD privacy
        env:
          SDD_PRIVATE_TERMS: ${{ secrets.SDD_PRIVATE_TERMS }}
          PRIVACY_BASE: ${{ github.event_name == 'pull_request' && format('origin/{0}', github.base_ref) || github.event.before }}
        run: uv run --no-sync parrot sdd closeout check-privacy --base "$PRIVACY_BASE"
```

**Why** — The empty secret remains explicitly set on fork requests. The shell receives only the quoted ref argument. Keep fetch-depth zero and propagate the command result.

### FILL IN checklist

- [ ] No design gaps. Verify the anchored edit and the behavior below.

## Acceptance Criteria

Covers: AC12, AC16, AC18

- [ ] PR and push events use their prescribed base and full history. Both exit 1 and exit 2 fail CI.
- [ ] No term value enters argv or logs. Empty terms skip only term matching and no private artifact is uploaded.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_check_secret_leaks.py::test_leak_removed_by_a_later_commit_still_blocks -q`
- `pytest packages/ai-parrot/tests/sdd/test_check_secret_leaks.py::test_leak_in_merge_resolution_blocks -q`
- `pytest packages/ai-parrot/tests/sdd/test_check_secret_leaks.py::test_unknown_base_fails_closed -q`

## Test Specification

Check both event expressions, an empty secret, a removed violation and a missing base. Require both nonzero statuses to fail the step. The declared nodes exercise shared traversal. Also run the prerequisite guard suite for private path-only commits, history failures and removals, and inspect the CI diff for secret handling. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6902
- Feature: private-sdd-research
- Implementation SHA: 2ab8fbc2e07d441a0921843f02e187d63980aa27
- Closed at (UTC): 2026-12-30T02:36:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 58s · Tokens: n/a |
