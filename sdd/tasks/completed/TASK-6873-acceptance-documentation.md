# TASK-6873: Documentation — wiki/sdd-tooling/sdd/acceptance.md

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6862, TASK-6864, TASK-6866, TASK-6867, TASK-6868, TASK-6872
**Assigned-to**: unassigned

---

## Context

Operators need one guide that explains why a task can be done while its feature is still open. See §2 and §3 M5 of the approved spec.

## Scope

**Ladder**: R7 · reuses Dispatch at `packages/ai-parrot/src/parrot/sdd/cli.py:299`. Does NOT Exist D5 (query: `rg 'converge check' .claude/commands .agent/workflows .agents/skills`) · est. 190 LOC for M5 across all its tasks.

- Write the operator guide.

**NOT in scope** — One wiki page only. No generated API pages, runner configuration or code edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/acceptance.md` | CREATE | Write the operator guide. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new Python imports required for these edits.

### Existing Signatures to Use

- The template and documentation command define this task’s interface.

Follow `sdd/templates/techwiki-page.md:1-35` and spec lines 781-789. Validate `ref:` targets at defining-module granularity.

### Does NOT Exist

- No pre-existing acceptance page. Do not invent a reference URL or an API symbol.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/acceptance.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

### Pattern to Follow

Needs parser and criteria example from TASK-6862. Needs coverage findings returned by check_acceptance from TASK-6864. Needs HostVerification, ConvergenceReport and check_convergence from TASK-6866. Needs apply_remediation recovery and handoff from TASK-6867. Needs public CLI usage and prefixes from TASK-6868. Needs the validated lifecycle example for the operator guide from TASK-6872.

### Key Constraints

Preserve the §3 interface names, §7 dependency boundary and §5 exclusions. Use temporary data for mutable test inputs.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:369` and §6. Base checked at `ecbe0f8d46`.


## Implementation Blueprint

### Steps (in order)

1. Start from the techwiki page template. Link only actual public API modules and use the registered command syntax because the page ships to readers outside the source checkout.
2. Reproduce the verified four-row example with concrete sanitized JSON input and output, reviewed remapping and stable ID examples. Distinguish verified owners, missing evidence and required pending checks.
3. Document dry runs, host confirmation, pending tasks, two unsuccessful rounds, uncertain reservations and issue reuse after completion. Include safe retry instructions without production credentials.
4. Run the documentation check and inspect the declared page result. Fix page metadata and broken links within this page.

### `wiki/sdd-tooling/sdd/acceptance.md` (CREATE)

```text
---
title: Acceptance and coverage at SDD closeout
summary: Trace requirements to task evidence and recover incomplete work before release.
---

# Acceptance and coverage at SDD closeout

## Purpose
Follow a criterion from §5 to its owners and the host verification table.

## Public API
- [parse_criteria](ref:parrot.sdd.scripts.check_spec_criteria)
- [check_convergence](ref:parrot.sdd.scripts.converge)

## Configuration & Parameters
<!-- FILL IN: explain policy, digest and task fields — bounded by AC17 -->

## Usage Examples
<!-- FILL IN: show sanitized stdin, CLI output, four rows and recheck — bounded by AC17 -->

## Gotchas
<!-- FILL IN: dry run, stale evidence, recovery and escalation — bounded by AC17 -->

## Related
<!-- FILL IN: verify nearby workflow and validation guide links — bounded by AC17 -->
```

**Why** — Use module-level reference targets and sanitized data so examples survive a bundled wiki build.

### FILL IN checklist

- [ ] `wiki/sdd-tooling/sdd/acceptance.md` — Complete the verified four-row walkthrough, recovery guide and links (AC17).

## Acceptance Criteria

Covers: AC17

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC17** The §10 page documents commands, warning interpretation, recovery and examples. Documentation check reports the declared page.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/sdd-acceptance.spec.md --root .`

## Test Specification

Exercise the targeted regression commands and the following observable case. Run the documentation check and inspect the declared page result. Fix page metadata and broken links within this page.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6873
- Feature: sdd-acceptance
- Implementation SHA: 6c97569d19287d1ca65026a563ec0a099ea72399
- Closed at (UTC): 2026-12-29T16:46:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 349s · Tokens: 178051 |
