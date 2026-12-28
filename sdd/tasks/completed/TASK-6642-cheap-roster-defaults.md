# TASK-6642: Ship matching zero-ceiling cheap roster entries

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6632, TASK-6635
**Assigned-to**: unassigned

## Context

A zero default avoids routing positive scores on weak evidence. See §3 M3 defaults and §5 AC6.

## Scope

**Ladder**: R6 · reuses §6 MODIFY both `strong_models` anchors and roster page · est. 12 LOC across M3 defaults · YAML and documentation · AC6

Insert the exact cheap roster fragment beside strong_models in each complexity mapping. Correct nearby plain-seat comments and preserve all other keys, effort values, model IDs and ordering.

**NOT in scope**: Changing runtime logic or automatic calibration.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | MODIFY | Ship matching zero-ceiling cheap roster entries |
| `examples/sdd-coder-mcp.yaml` | MODIFY | Ship matching zero-ceiling cheap roster entries |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No imports. Preserve the existing file format.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103` — `class ComplexityPolicy(BaseModel):`

### Does NOT Exist

No cheap_models entries in either shipped configuration at base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml",
      "action": "MODIFY"
    },
    {
      "path": "examples/sdd-coder-mcp.yaml",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6642",
  "spec_path": "sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml",
      "action": "modify",
      "expected_sha256": "9c0b8570b9741119a6ee16fb98e224f4373dcbeb179736b3a9e8dfdffac9879f",
      "planned_changes": "Insert the exact cheap roster fragment beside strong_models in each complexity mapping. Correct nearby plain-seat comments and preserve all other keys, effort values, model IDs and ordering.",
      "blocks": [
        "impl-template"
      ]
    },
    {
      "path": "examples/sdd-coder-mcp.yaml",
      "action": "modify",
      "expected_sha256": "a8f48c7c771e3e8353dc9b439d07764f936951b21cbaab5c275ab197bf3494c9",
      "planned_changes": "Insert the exact cheap roster fragment beside strong_models in each complexity mapping. Correct nearby plain-seat comments and preserve all other keys, effort values, model IDs and ordering.",
      "blocks": [
        "impl-example"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "impl-template",
    "impl-example"
  ],
  "acceptance_criteria": [
    "Both files parse with qwen, minimax and native haiku cheap at zero. Keep ergo, gemini, gpt-5.6-terra and sonnet plain and all strong pairs unchanged."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py",
      "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py",
      "-q"
    ]
  ]
}
```

```yaml id=impl-template
# Insert immediately before strong_models under complexity. Update outdated plain-seat comments.
        # Measure before raising this strict ceiling. Preserve all strong identities.
        cheap_max_points: 0
        cheap_models:
          - {canonical_model: qwen, backend: nova, model: qwen.qwen3-coder-next}
          - {canonical_model: minimax, backend: nova, model: minimax.minimax-m2.5}
          - {canonical_model: haiku, backend: native, model: haiku}
```

```yaml id=impl-example
# Insert immediately before strong_models under complexity. Update outdated plain-seat comments.
        # Measure before raising this strict ceiling. Preserve all strong identities.
        cheap_max_points: 0
        cheap_models:
          - {canonical_model: qwen, backend: nova, model: qwen.qwen3-coder-next}
          - {canonical_model: minimax, backend: nova, model: minimax.minimax-m2.5}
          - {canonical_model: haiku, backend: native, model: haiku}
```

## Implementation Notes

TASK-6632 supplies cheap roster warnings. TASK-6635 supplies admission and retry enforcement. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Insert the exact cheap roster fragment beside strong_models in each complexity mapping. Correct nearby plain-seat comments and preserve all other keys, effort values, model IDs and ordering. A zero default avoids routing positive scores on weak evidence.
3. Insert the fragment in the existing complexity mapping before strong_models, preserving the eight-space indentation and keeping all existing identities in place.
4. Exercise the cases below to catch regressions in AC6.

### `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` (MODIFY)

```yaml
# occurrences: 1 (verified: grep -Fxc `        strong_models:` packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml)
# MODIFY — `        strong_models:` (verified: packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:50)
        # Measure before raising this strict ceiling. Preserve all strong identities.
        cheap_max_points: 0
        cheap_models:
          - {canonical_model: qwen, backend: nova, model: qwen.qwen3-coder-next}
          - {canonical_model: minimax, backend: nova, model: minimax.minimax-m2.5}
          - {canonical_model: haiku, backend: native, model: haiku}
```

**Why**: A zero default avoids routing positive scores on weak evidence.

### `examples/sdd-coder-mcp.yaml` (MODIFY)

```yaml
# occurrences: 1 (verified: grep -Fxc `        strong_models:` examples/sdd-coder-mcp.yaml)
# MODIFY — `        strong_models:` (verified: examples/sdd-coder-mcp.yaml:93)
        # Measure before raising this strict ceiling. Preserve all strong identities.
        cheap_max_points: 0
        cheap_models:
          - {canonical_model: qwen, backend: nova, model: qwen.qwen3-coder-next}
          - {canonical_model: minimax, backend: nova, model: minimax.minimax-m2.5}
          - {canonical_model: haiku, backend: native, model: haiku}
```

**Why**: A zero default avoids routing positive scores on weak evidence.

### FILL IN checklist

- [ ] Both files parse with qwen, minimax and native haiku cheap at zero. Keep ergo, gemini, gpt-5.6-terra and sonnet plain and all strong pairs unchanged.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Both files parse with qwen, minimax and native haiku cheap at zero. Keep ergo, gemini, gpt-5.6-terra and sonnet plain and all strong pairs unchanged.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`

## Test Specification

Parse both examples. Compare normalized identities, validate against ComplexityPolicy and confirm the two existing roster suites still pass.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6642
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 36d152865594a97645c992236cb4cf0297655a73
- Closed at (UTC): 2026-12-19T04:56:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 1 · Duration: 113 · Tokens: 661289 in / 4033 out |
