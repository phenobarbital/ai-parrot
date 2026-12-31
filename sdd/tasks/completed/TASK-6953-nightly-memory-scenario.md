# TASK-6953: Register and verify the optional nightly scenario

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6952
**Assigned-to**: unassigned

---

## Context

§3 M5 — Nightly CI must select the same deterministic node without changing its required set or prestarting a target.

---

## Scope

**Ladder**: R7 · reuses `e2e_supervisor_factory` — verified: `packages/ai-parrot-server/tests/e2e/conftest.py:43`. No reset tool exists on the target: Does NOT Exist `wm_reset` / `wm_clear` (query: `tools/list` against a running `mcp-toolkit` child, 13 tools) · est. ~160 LOC

- Insert the optional deterministic scenario before the run timeout.
- Assert the scenario contract against the real loaded plan.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/e2e/plans/deterministic.md` | MODIFY | Insert the optional deterministic scenario before the run timeout |
| `tests/sdd_scripts/test_e2e_ci_plans.py` | MODIFY | Assert the scenario contract against the real loaded plan |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No Python imports are needed for this change.

### Existing Signatures to Use

The existing helper uses load_plan with worktree=_REPO_ROOT. ScenarioSpec has id, node_ids, tier, target_ids, required and timeout_s. Compare the entry with `sdd/tasks/e2e/stateful-test-hypothesis.md`. The existing plan retains FEAT-581 and run_timeout_s 1800.

- `tests/sdd_scripts/test_e2e_ci_plans.py:72` — `_load_deterministic_plan()`
- `tests/sdd_scripts/test_e2e_ci_plans.py:99` — `test_deterministic_plan_browser_scenario_is_present_but_not_required() -> None`
- `tests/sdd_scripts/test_e2e_ci_plans.py:92` — `test_deterministic_plan_required_scenarios_cover_exactly_the_frozen_node_ids() -> None`
- `packages/ai-parrot-server/src/parrot/e2e/plan.py:46` — `load_plan(path: Path, *, worktree: Path) -> E2EPlan`
- `packages/ai-parrot-server/src/parrot/e2e/models.py:179` — `ScenarioSpec`

### Does NOT Exist

The nightly plan has no mcp-http-working-memory-machine entry. No new workflow or runner hook is needed.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/e2e/plans/deterministic.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_e2e_ci_plans.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:tests/sdd_scripts/test_e2e_ci_plans.py#_load_deterministic_plan",
    "sym:tests/sdd_scripts/test_e2e_ci_plans.py#test_deterministic_plan_browser_scenario_is_present_but_not_required",
    "sym:tests/sdd_scripts/test_e2e_ci_plans.py#test_deterministic_plan_required_scenarios_cover_exactly_the_frozen_node_ids",
    "sym:packages/ai-parrot-server/src/parrot/e2e/plan.py#load_plan",
    "sym:packages/ai-parrot-server/src/parrot/e2e/models.py#ScenarioSpec"
  ]
}
```

---

## Implementation Notes

The CI plan regression checks the real test_mcp_http_stateful.py node created by TASK-6952.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Copy the scenario from the feature plan into the nightly scenario list to keep node identity and timeout aligned.
2. Load the actual plan through the existing helper to test parsed behavior. Keep the frozen required IDs unchanged to detect policy drift.

### `packages/ai-parrot-server/tests/e2e/plans/deterministic.md` (MODIFY)

```yaml
# occurrences: 1 (grep -Fxc 'run_timeout_s: 1800' packages/ai-parrot-server/tests/e2e/plans/deterministic.md)
# Anchor at packages/ai-parrot-server/tests/e2e/plans/deterministic.md:60 — `run_timeout_s: 1800`
# BEFORE the anchored top-level field, keeping two spaces before the dash
  - id: mcp-http-working-memory-machine
    tier: deterministic
    target_ids: []
    required: false
    node_ids:
      - packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py::test_working_memory_machine_over_http
    timeout_s: 120
    assertions:
      - "A generated working-memory state machine agrees with its model on every step over the real HTTP MCP target"
```

**Why**: The test owns its supervised child. An empty target list avoids a second launch.

### `tests/sdd_scripts/test_e2e_ci_plans.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc 'def test_deterministic_plan_browser_scenario_is_present_but_not_required() -> None:' tests/sdd_scripts/test_e2e_ci_plans.py)
# Anchor at tests/sdd_scripts/test_e2e_ci_plans.py:99 — `def test_deterministic_plan_browser_scenario_is_present_but_not_required() -> None:`
# BEFORE the anchored test, with existing imports
def test_working_memory_machine_plan() -> None:
    """Check all attributes of the optional working-memory scenario."""
    plan = _load_deterministic_plan()
    matches = [item for item in plan.scenarios if item.id == "mcp-http-working-memory-machine"]
    expected = (
        "packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py"
        "::test_working_memory_machine_over_http"
    )
    # FILL IN: AC12 check one match, full node list, tier, target_ids, required, timeout and on-disk file.
```

**Why**: An exact count catches both missing and duplicate entries. The file check protects the scheduled runner.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/tests/e2e/plans/deterministic.md` — Insert the optional deterministic scenario before the run timeout. Check the constraints above against AC4, AC12.
- [ ] `tests/sdd_scripts/test_e2e_ci_plans.py` — Assert the scenario contract against the real loaded plan. Check the constraints above against AC4, AC12.

---

## Acceptance Criteria

Covers: AC4, AC12

- [ ] One deterministic scenario has the exact ID and sole node, required false, no target IDs, timeout 120 and an existing test file.
- [ ] The frozen required set and plan-wide policy remain unchanged and the full plan test module passes.

## Validation Commands

- `pytest -q tests/sdd_scripts/test_e2e_ci_plans.py`

---

## Test Specification

Assert (_REPO_ROOT / expected.split("::", 1)[0]).is_file(). Keep the existing browser scenario and the required-node equality test. Do not start a child during plan tests.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6953
- Feature: stateful-test-hypothesis
- Implementation SHA: d97cbdc67fa56d3a368c2bce425640cd713483dd
- Closed at (UTC): 2026-12-31T20:17:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 74s · Tokens: n/a |
