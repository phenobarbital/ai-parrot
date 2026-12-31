# TASK-6945: Pin Hypothesis for workspace and CI tests

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

§3 M7 — CI selects the workspace dev group and MCP extra. The optional core dev extra alone cannot guarantee a reproducible state machine run.

---

## Scope

**Ladder**: R5 · reuses Existing `ai-parrot[dev]` extra at `packages/ai-parrot/pyproject.toml:901` and lock version at `uv.lock:6631`. The workspace dev group at `pyproject.toml:62` omits it. · est. ~2 LOC

- Add the exact Hypothesis version to the workspace dev group.
- Align the existing dev requirements pin.
- Regenerate the workspace dev dependency and metadata.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `pyproject.toml` | MODIFY | Add the exact Hypothesis version to the workspace dev group |
| `requirements/requirements-dev.txt` | MODIFY | Align the existing dev requirements pin |
| `uv.lock` | MODIFY | Regenerate the workspace dev dependency and metadata |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No Python imports are needed for this change.

### Existing Signatures to Use

The core dev extra at `packages/ai-parrot/pyproject.toml:901` permits `hypothesis>=6.100`. The workspace tables start at `uv.lock:2538,2586`. The package at lines 6631–6632 resolves to 6.170.15. See `.github/workflows/e2e.yml:60` for the CI selection.

- `tests/sdd_scripts/test_e2e_ci_plans.py:280` — `test_deterministic_job_runs_the_declared_plan_and_has_no_secrets_reference()`

### Does NOT Exist

No workspace dev Hypothesis pin exists. The core extra is separate and stays unchanged.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "requirements/requirements-dev.txt",
      "action": "MODIFY"
    },
    {
      "path": "uv.lock",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:tests/sdd_scripts/test_e2e_ci_plans.py#test_deterministic_job_runs_the_declared_plan_and_has_no_secrets_reference"
  ]
}
```

---

## Implementation Notes

Exclusive because pyproject.toml and uv.lock control the shared workspace resolver and CI environment.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Align the two dev pins with the locked release to preserve deterministic programs across machines.
2. Run `uv lock` at the worktree root and inspect the workspace dev dependency and requires-dev metadata to detect unrelated churn.
3. Verify the frozen CI export before the smoke test because an existing local installation can mask a missing CI dependency. Never run uv sync in the worktree.

### `pyproject.toml` (MODIFY)

```text
# occurrences: 1 (grep -Fxc '    "pytest-timeout>=2.3",' pyproject.toml)
# Anchor at pyproject.toml:77 — `    "pytest-timeout>=2.3",`
# AFTER the anchor in [dependency-groups].dev
    "hypothesis==6.170.15",
```

**Why**: The CI install includes this group.

### `requirements/requirements-dev.txt` (MODIFY)

```text
# occurrences: 1 (grep -Fxc 'hypothesis==6.168.2' requirements/requirements-dev.txt)
# Anchor at requirements/requirements-dev.txt:6 — `hypothesis==6.168.2`
# REPLACE the anchored line
hypothesis==6.170.15
```

**Why**: Both developer install paths need the same generator version.

### `uv.lock` (MODIFY)

```text
# occurrences: 1 (grep -Fxc 'name = "ai-parrot-workspace"' uv.lock)
# Anchor at uv.lock:2482 — `name = "ai-parrot-workspace"`
# REGENERATE with uv lock, never edit by hand.
# FILL IN: inspect [package.dev-dependencies] and [package.metadata.requires-dev] for the pin (AC16).
```

**Why**: uv owns the lock format and already resolves this release.

### FILL IN checklist

- [ ] `pyproject.toml` — Add the exact Hypothesis version to the workspace dev group. Check the constraints above against AC4, AC15, AC16.
- [ ] `requirements/requirements-dev.txt` — Align the existing dev requirements pin. Check the constraints above against AC4, AC15, AC16.
- [ ] `uv.lock` — Regenerate the workspace dev dependency and metadata. Check the constraints above against AC4, AC15, AC16.

---

## Acceptance Criteria

Covers: AC4, AC15, AC16

- [ ] The two pins match 6.170.15 and the workspace lock passes `uv lock --check`.
- [ ] The §4 frozen export selects exactly 6.170.15 without the core dev extra.
- [ ] Only the three listed dev files change. No runtime, source, workflow or test edits.

## Validation Commands

- `pytest -q tests/sdd_scripts/test_e2e_ci_plans.py::test_deterministic_job_runs_the_declared_plan_and_has_no_secrets_reference`

---

## Test Specification

Run `uv lock --check` and, with Bash pipefail enabled, `uv export --frozen --all-packages --extra mcp --no-hashes | grep -E '^hypothesis==6\.170\.15([ ;]|$)'`. Both must succeed. Use the existing deterministic CI job test to confirm the workflow still runs the intended plan. This check alone cannot establish the installed version. The export is the decisive CI check.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6945
- Feature: stateful-test-hypothesis
- Implementation SHA: b4c7409ffa9e6fad77b135d6ab5a7e574010c843
- Closed at (UTC): 2026-12-31T19:40:30+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | uv lock --check (online) :: command=uv lock --check :: prerequisite=network access to pypi.org |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 180s · Tokens: n/a |
