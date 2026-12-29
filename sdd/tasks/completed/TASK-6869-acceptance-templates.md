# TASK-6869: Publish criterion examples and the acceptance index schema

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6862, TASK-6864
**Assigned-to**: unassigned

---

## Context

A copyable spec and matching task must teach the same ID grammar and ownership rules as the graph checker. See §2 and §3 M5 of the approved spec.

## Scope

**Ladder**: R7 · reuses Dispatch at `packages/ai-parrot/src/parrot/sdd/cli.py:299`. Does NOT Exist D5 (query: `rg 'converge check' .claude/commands .agent/workflows .agents/skills`) · est. 190 LOC for M5 across all its tasks.

- Number observable spec criteria.
- Ship the numbered examples.
- Place one Covers line.
- Ship the ownership example.
- Document the per-feature contract.
- Ship the workflow schema.
- Explain the operator lifecycle.

**NOT in scope** — No rewriting existing specs or enabling the policy before consumers are installed.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/templates/spec.md` | MODIFY | Number observable spec criteria. |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md` | MODIFY | Ship the numbered examples. |
| `sdd/templates/task.md` | MODIFY | Place one Covers line. |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` | MODIFY | Ship the ownership example. |
| `sdd/WORKFLOW.md` | MODIFY | Document the per-feature contract. |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` | MODIFY | Ship the workflow schema. |
| `docs/sdd/WORKFLOW.md` | MODIFY | Explain the operator lifecycle. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new Python imports required for these edits.

### Existing Signatures to Use

- `def check_graph(index_path: Path, root: Path) -> GraphReport` — `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591`.

Use `sdd/WORKFLOW.md:247-284` for per-spec fields, `sdd/templates/spec.md:271-283` for §5 and `sdd/templates/task.md:275-291` for the acceptance/validation boundary.

### Does NOT Exist

- No canonical acceptance fields in the current workflow example. Avoid adopting a legacy reverse map as the new writer format.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/templates/spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/templates/task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "docs/sdd/WORKFLOW.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Needs the criteria parser for validating the template example from TASK-6862. Needs the coverage mapping and digest contract for the index example from TASK-6864.

### Key Constraints

Preserve unrelated instructions and host-specific differences. Match installed behavior and avoid overwriting whole procedures from another host.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:369` and §6. Base checked at `ecbe0f8d46`.
- `sdd/templates/spec.md:271` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md:271` — one exact anchor.
- `sdd/templates/task.md:275` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md:275` — one exact anchor.
- `sdd/WORKFLOW.md:247` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md:247` — one exact anchor.
- `docs/sdd/WORKFLOW.md:35` — one exact anchor.

## Implementation Blueprint

### Steps (in order)

1. Replace placeholder checkboxes with numbered observable examples in both spec templates. Preserve the existing §4 contract, ladder and governing sections because their parsers rely on exact headings.
2. Add a single Covers line to the acceptance section of both task templates. Distinguish the spec-level list from task-local verification bullets and retain the Validation Commands boundary.
3. Document opt-in fields, digest inputs, status and history semantics in the workflow schema and lifecycle guide. Keep the absent-policy path advisory, skip briefs and hotfixes, and require a reviewed remap for revised text.
4. Compare each changed section with its installed twin, run the parser on an instantiated example, then verify both agreeing and mismatched owner lists in a temporary index.
5. Run the template example parser test in tests/sdd_scripts/test_spec_validation_contract_template.py separately from the cached feature suite to catch §4 drift.

### `sdd/templates/spec.md` (MODIFY)

```text
# Anchor (verified: sdd/templates/spec.md:271)
# occurrences: 1 (verified: grep -Fxc -- '## 5. Acceptance Criteria' sdd/templates/spec.md)
## 5. Acceptance Criteria
- [ ] **AC1** Exporting an empty selection emits one CSV header row.
- [ ] **AC2** Exporting one selected record emits the header and exactly one data row.
- [ ] **AC3** An unreadable source reports an error and leaves the destination unchanged.
# FILL IN: Replace the previous examples and explain stable IDs outside checkbox text — bounded by AC2
```

**Why** — Concrete observable statements illustrate the numbered grammar without placeholder findings.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md:271)
# occurrences: 1 (verified: grep -Fxc -- '## 5. Acceptance Criteria' packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md)
## 5. Acceptance Criteria
- [ ] **AC1** Exporting an empty selection emits one CSV header row.
- [ ] **AC2** Exporting one selected record emits the header and exactly one data row.
- [ ] **AC3** An unreadable source reports an error and leaves the destination unchanged.
# FILL IN: Replace the previous examples and explain stable IDs outside checkbox text — bounded by AC2
```

**Why** — Concrete observable statements illustrate the numbered grammar without placeholder findings.

### `sdd/templates/task.md` (MODIFY)

```text
# Anchor (verified: sdd/templates/task.md:275)
# occurrences: 1 (verified: grep -Fxc -- '## Acceptance Criteria' sdd/templates/task.md)
# Insert below the quoted heading
> Covers: AC1, AC3
# Omit the quote prefix when inserting the line.
# FILL IN: Place this once under Acceptance Criteria and explain replacement with the actual owner set — bounded by AC3
```

**Why** — Separate machine-readable ownership from the local definition of done.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md:275)
# occurrences: 1 (verified: grep -Fxc -- '## Acceptance Criteria' packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md)
# Insert below the quoted heading
> Covers: AC1, AC3
# Omit the quote prefix when inserting the line.
# FILL IN: Place this once under Acceptance Criteria and explain replacement with the actual owner set — bounded by AC3
```

**Why** — Separate machine-readable ownership from the local definition of done.

### `sdd/WORKFLOW.md` (MODIFY)

```text
# Anchor (verified: sdd/WORKFLOW.md:247)
# occurrences: 1 (verified: grep -Fxc -- '## Per-Spec Index Schema (`sdd/tasks/index/<feature-slug>.json`, FEAT-145)' sdd/WORKFLOW.md)
## Per-Spec Index Schema (`sdd/tasks/index/<feature-slug>.json`, FEAT-145)
New ordinary feature indexes require acceptance_contract and acceptance_contract_sha.
Each task records canonical acceptance_criteria matching its Covers line.
Only host closeout first stamps a required feature after a fresh check and confirmation.
Keep legacy indexes advisory. Reuse open work and route completed features through sdd-fix.
# FILL IN: Document digest normalization, reviewed remaps and append-only acceptance_rounds in the existing lifecycle or schema — bounded by AC5
```

**Why** — A feature can have all tasks done while host acceptance remains pending.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md:247)
# occurrences: 1 (verified: grep -Fxc -- '## Per-Spec Index Schema (`sdd/tasks/index/<feature-slug>.json`, FEAT-145)' packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md)
## Per-Spec Index Schema (`sdd/tasks/index/<feature-slug>.json`, FEAT-145)
New ordinary feature indexes require acceptance_contract and acceptance_contract_sha.
Each task records canonical acceptance_criteria matching its Covers line.
Only host closeout first stamps a required feature after a fresh check and confirmation.
Keep legacy indexes advisory. Reuse open work and route completed features through sdd-fix.
# FILL IN: Document digest normalization, reviewed remaps and append-only acceptance_rounds in the existing lifecycle or schema — bounded by AC5
```

**Why** — A feature can have all tasks done while host acceptance remains pending.

### `docs/sdd/WORKFLOW.md` (MODIFY)

```text
# Anchor (verified: docs/sdd/WORKFLOW.md:35)
# occurrences: 1 (verified: grep -Fxc -- '## Lifecycle' docs/sdd/WORKFLOW.md)
## Lifecycle
New ordinary feature indexes require acceptance_contract and acceptance_contract_sha.
Each task records canonical acceptance_criteria matching its Covers line.
Only host closeout first stamps a required feature after a fresh check and confirmation.
Keep legacy indexes advisory. Reuse open work and route completed features through sdd-fix.
# FILL IN: Document digest normalization, reviewed remaps and append-only acceptance_rounds in the existing lifecycle or schema — bounded by AC5
```

**Why** — A feature can have all tasks done while host acceptance remains pending.

### FILL IN checklist

- [ ] `sdd/templates/spec.md` — Replace the previous examples and explain stable IDs outside checkbox text (AC2).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md` — Replace the previous examples and explain stable IDs outside checkbox text (AC2).
- [ ] `sdd/templates/task.md` — Place this once under Acceptance Criteria and explain replacement with the actual owner set (AC3).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` — Place this once under Acceptance Criteria and explain replacement with the actual owner set (AC3).
- [ ] `sdd/WORKFLOW.md` — Document digest normalization, reviewed remaps and append-only acceptance_rounds in the existing lifecycle or schema (AC5).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` — Document digest normalization, reviewed remaps and append-only acceptance_rounds in the existing lifecycle or schema (AC5).
- [ ] `docs/sdd/WORKFLOW.md` — Document digest normalization, reviewed remaps and append-only acceptance_rounds in the existing lifecycle or schema (AC5).

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4, AC5, AC16

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC1** The criteria CLI reads only §5, emits ordered IDs, text, checked state and source lines, and returns 0/1/2 for the documented cases.
- [ ] **AC2** AC1, AC-1 and AC01 canonicalize identically. Collisions, zero, malformed IDs, unnumbered criteria, empty sections and placeholders fail. Formatting and checked state leave the digest stable. Changed text invalidates it.
- [ ] **AC3** New ordinary feature indexes and tasks agree on stable IDs. Graph checking rejects uncovered, unknown, missing, duplicate, inconsistent and stale ownership with actionable diagnostics.
- [ ] **AC4** Legacy acceptance checks only warn. No automatic migration or repair occurs. Existing validation, brief and hotfix paths retain behavior.
- [ ] **AC5** Finalizing the last required task preserves its note and stamp while leaving feature completion unset. Status distinguishes ready from closed. A confirmed fresh host pass stamps once.
- [ ] **AC16** All three source and installed workflows agree on the new contracts. CLI help, §4 tests and the isolated wheel scenario pass with no added dependency or undeclared public surface.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_task_graph.py::test_required_docs_validation_command_is_registered -q`

## Test Specification

Exercise the targeted regression commands and the following observable case. Run the template example parser test in tests/sdd_scripts/test_spec_validation_contract_template.py separately from the cached feature suite to catch §4 drift.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6869
- Feature: sdd-acceptance
- Implementation SHA: b18edf101ba1989afc5c45afcb33f41d00168f4d
- Closed at (UTC): 2026-12-29T13:05:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 154s · Tokens: n/a |
