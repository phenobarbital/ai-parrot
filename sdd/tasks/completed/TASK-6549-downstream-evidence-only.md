# TASK-6549: Take downstream_tasks out of the classification

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6548
**Assigned-to**: unassigned

---

## Context

Spec §2 "Downstream (G2)" and §3 Module 2. The metric measures the position in the plan, not difficulty, and penalises splitting work. Covers AC5, AC6 and the integration test.

---

## Scope

**Ladder**: R6 · reuses `ComplexityPolicy.bands` (`complexity_models.py:130`) · est. 5 LOC

- Remove `downstream_tasks` from the default `bands`, `hard_limits` and `two_point_thresholds`; set the default version to `v2`.
- Make `evaluate_complexity` score the metrics named in `policy.bands`.
- Update the tests that fix the old defaults; add the two M2 tests and the routing integration test.

**NOT in scope**: the dependency collector (evidence keeps the value), thresholds, `score_threshold`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | Default policy without downstream_tasks; version v2; docstring |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py` | MODIFY | Metric list from the policy; docstring |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py` | MODIFY | M2 tests; old downstream hard-limit test |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` | MODIFY | Default bands and hard limits assertions |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py` | MODIFY | Integration test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity  # verified: complexity.py:304
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy, MetricEvidence  # verified: complexity_models.py:103
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py
def evaluate_complexity(evidence: ComplexityEvidence, policy: ComplexityPolicy) -> ComplexityAssessment  # line 304; metric_names list at line 322
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py
class ComplexityPolicy(BaseModel):  # line 103; version at 128, bands at 130; validators require hard_limits/two_point_thresholds keys to be in bands
# test_models.py:155-171 assert policy.bands["downstream_tasks"] and policy.hard_limits["downstream_tasks"]
```

### Does NOT Exist
- ~~a policy flag that disables a metric~~ — leaving the key out of `bands` is the mechanism.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py#evaluate_complexity",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy"
  ]
}
```

---

## Implementation Notes

- `hard_limits` is already read from the policy, so no change is needed there.
- `component_points` no longer has a `downstream_tasks` key by default; no other source reads it.
- `test_evaluate_complex_task_*` with a point sum: if removing downstream leaves it below 5, raise another metric in the fixture, not the threshold.
- Tests that pass `version="v1"` explicitly stay as they are.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the three default dicts and the version — *why*: the policy is the single list of scored metrics.
2. Replace the hardcoded list in the evaluator — *why*: otherwise the missing key would count as `unknown`.
3. Update old assertions, then add the new tests.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` (MODIFY)
```python
# occurrences: 1 — REPLACE `    version: str = "v1"` (line 128)
    version: str = "v2"
# occurrences: 1 — DELETE `            "downstream_tasks": (0, 1),` (line 137)
# occurrences: 2 — DELETE `            "downstream_tasks": 5,` after `"blast_symbols": 30,` (line 144) and after `"acceptance_criteria": 8,` (line 154)
```
### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py` (MODIFY)
```python
# occurrences: 1 — REPLACE the whole `    metric_names = [ ... ]` literal and its comment (line 321-329)
    # The policy names the scored metrics; a collected metric without a band is evidence only.
    metric_names = list(policy.bands)
```
**Why**: a custom policy that still declares the band keeps the old behaviour.

### FILL IN checklist
- [ ] both docstrings — say that `bands` is the list of scored metrics and drop downstream from the named triggers.
- [ ] `test_evaluate_complex_task_hard_limit_downstream` — build its policy with downstream in all three dicts and rename it to `test_custom_policy_can_still_score_downstream`.

---

## Acceptance Criteria

- [ ] AC5 — under the default policy no `downstream_tasks` value or state changes the classification.
- [ ] AC6 — evidence still records it, and the default version is `v2`.
- [ ] `plan()` gives a docs task that references a high-impact symbol a plain seat.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `test_downstream_never_changes_classification` | value 22, `unknown` and missing each leave a low-score task `standard` |
| `test_custom_policy_can_still_score_downstream` | a policy with the band and limit returns `complex` and `hard_limit_downstream_tasks` |
| `test_doc_task_routes_to_plain_seat` | in `test_complexity_routing.py`, after line 402's test. Rewrite TASK-0001's file in the sandbox so it modifies `README.md` and declares `sym:pkg/hub.py#Hub`; commit; real `plan()` with `mixed_roster` gives `standard` and seat `w1`. No wiki plane exists there, so this also proves none is needed |

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6549
- Feature: sdd-complexity-blast-scope
- Implementation SHA: 02a5a08c059ee2f5346579c382248009e9f7476b
- Closed at (UTC): 2026-12-17T00:24:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 231.9s · Tokens: 3968062/11483 |
