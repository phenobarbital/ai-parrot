# TASK-6954: Documentation — wiki/bots/testing/stateful-testing.md

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6946, TASK-6947, TASK-6948, TASK-6949, TASK-6950, TASK-6951, TASK-6952, TASK-6953
**Assigned-to**: unassigned

---

## Context

§10 — Provide one practical guide for contributors writing or diagnosing a generated sequence. The API is test-only.

---

## Scope

- Write the stateful testing guide from the techwiki template.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/testing/stateful-testing.md` | CREATE | Write the stateful testing guide from the techwiki template |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No Python imports are needed for this change.

### Existing Signatures to Use

Use `sdd/templates/techwiki-page.md` and `wiki/bots/testing/agentic-e2e.md`. Verify examples against the landed make_toolmanager_machine(), make_agent_registry_machine(tmp_root), make_state_store_machine(tmp_root), make_working_memory_machine(driver_factory, run, namespaces), InProcessDriver and HttpDriver. Use the actual test_working_memory_machine_over_http node and parsed nightly scenario.

### Does NOT Exist

No runtime parrot.testing package, generated API modules or additional wiki index edit is declared in §6 or §10.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/bots/testing/stateful-testing.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

Takes settings and bridges from TASK-6946, ToolManager from TASK-6947, registry regressions from TASK-6948, the model from TASK-6949, state-store example from TASK-6950, HTTP outcomes from TASK-6951, node from TASK-6952 and nightly scenario from TASK-6953.

---

## Implementation Blueprint

### Steps (in order)

1. Use the techwiki template and the sibling E2E guide so the new page renders in the existing wiki.
2. Trace a rule through the model, both async bridges and strict driver outcomes to explain when a failure indicates a real regression.
3. Check the §4 timings and cache isolation against the finished tests to avoid documenting unverified behavior. Run the spec-scoped wiki check.

### `wiki/bots/testing/stateful-testing.md` (CREATE)

```markdown
---
title: Stateful testing with Hypothesis
summary: Build a model, check generated sequences and reproduce a failing step in AI-Parrot.
---

# Stateful testing with Hypothesis

## Purpose

FILL IN: AC17 explain factories, per-example state, plain models and post-step invariants.

## Public API

FILL IN: AC17 show the two test fixtures, their three roots and the interfaces for settings and both bridges.

## Configuration & Parameters

FILL IN: AC14 and AC17 cover the dev pin, gate and nightly budgets, HYPOTHESIS_PROFILE,
external HYPOTHESIS_STORAGE_DIRECTORY, CI health checks and PARROT_TEST_E2E.

## Usage Examples

FILL IN: AC17 use a verified synchronous rule, the pytest wrapper and both driver paths.
Include the exact supervised invocation and result checks.

## Gotchas

FILL IN: AC17 explain prefix cleanup, strict missing-key checks, timeout handling,
separate registry xfails, and committing a shrunk sequence as a directed regression.

## Related

- [Agentic end-to-end testing](agentic-e2e.md) covers supervision and evidence.
```

**Why**: A single guide can show how the same model works over both transports without creating API reference modules.

### FILL IN checklist

- [ ] `wiki/bots/testing/stateful-testing.md` — Write the stateful testing guide from the techwiki template. Check the constraints above against AC4, AC14, AC15, AC17.

---

## Acceptance Criteria

Covers: AC4, AC14, AC15, AC17

- [ ] The single declared page includes working examples, fixture roots, settings, bridges, driver diagnostics and reproducing a shrunk failure.
- [ ] The guide checks the exact optional result and each phase. Record the combined four-module duration and wire duration separately with §4 storage isolation.
- [ ] The spec-scoped wiki check passes. The feature diff stays within declared files, contains its feature plan and changes no packages/*/src files.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/stateful-test-hypothesis.spec.md --root .`

---

## Test Specification

Check the page and its sibling link. At feature validation, use the §4 gate environment and run `pytest -q --durations=0 packages/ai-parrot/tests/tools/test_toolmanager_stateful.py packages/ai-parrot/tests/registry/test_agent_registry_stateful.py packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py` together (≤20 s). Check the current wire result separately (≤60 s). Confirm no checkout .hypothesis is created and no examples persist in the fresh external storage. Record evidence with the run logs, keeping machine-specific timings out of the guide.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6954
- Feature: stateful-test-hypothesis
- Implementation SHA: 2889fc7767bf05743934c3025b8c2a384a20e4bf
- Closed at (UTC): 2026-12-31T20:22:31+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 185s · Tokens: n/a |
