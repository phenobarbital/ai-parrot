# TASK-6789: Documentation — SDD coder orchestrator

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6774, TASK-6775, TASK-6776, TASK-6777, TASK-6778, TASK-6781, TASK-6782, TASK-6783, TASK-6784, TASK-6785, TASK-6786, TASK-6787, TASK-6788
**Assigned-to**: unassigned

## Context

Update the existing page using sdd/templates/techwiki-page.md. Explain candidate-only rollout, both MCP signatures, input/output limits, exact MCP identity, engine redaction and the authoritative original log. See spec §3 and §5. TASK-6774 supplies UtilityCandidate. TASK-6775 supplies scoped request fields. TASK-6776 supplies utility_candidates. TASK-6777 supplies scope errors. TASK-6778 supplies coder_record_candidate. TASK-6781 supplies UtilityCall receipts. TASK-6782 supplies utility_calls. TASK-6783 supplies budget_unverified and log limits. TASK-6784 supplies condensation result and fallback reasons. TASK-6785 supplies coder_condense_validation. TASK-6786 supplies worker fallback procedure. TASK-6787 supplies verified baseline comparison. TASK-6788 supplies verified MCP round trip.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver documentation — SDD coder orchestrator. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Documentation — SDD coder orchestrator |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Text-only edit. The worker consumes the registered tool names and scopes described below.

### Existing Signatures to Use

- `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:72` — `## The roster`

### Does NOT Exist

coder_record_candidate and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Update the existing page using sdd/templates/techwiki-page.md. Explain candidate-only rollout, both MCP signatures, input/output limits, exact MCP identity, engine redaction and the authoritative original log.
2. Show how to read self/fallback counts, distinct features, terminal outcomes and missing usage. Describe priced worker-only baseline versus combined worker and model cost, conservative reservations, one local fallback and two or three real features before expansion.
3. Run parrot sdd techwiki check --spec sdd/specs/sdd-coder-utility-seat.spec.md --root . against the final page.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)

Verbatim anchor at line 72, 1 exact occurrence.

```text
## The roster
```

Apply the ordered edits above within this module.

### FILL IN checklist

- [ ] Both public tools, cost comparison, fallback and privacy are documented against the verified interfaces.
- [ ] The feature-specific techwiki check passes.

## Acceptance Criteria

- [ ] Both public tools, cost comparison, fallback and privacy are documented against the verified interfaces.
- [ ] The feature-specific techwiki check passes.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_utility_worker_contract_matches_toolkit`

## Test Specification

Run the feature-specific techwiki command in the blueprint in addition to the public-interface parity test.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6789
- Feature: sdd-coder-utility-seat
- Implementation SHA: 5644346938861e05b746070cd7f18d9e8160bac5
- Closed at (UTC): 2026-12-23T15:30:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 231s · Tokens: 151809 |
