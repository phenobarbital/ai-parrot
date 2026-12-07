# TASK-6073: Documentation — antigravity-coder-seats.md and sdd-coder-orchestrator.md

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6067, TASK-6069, TASK-6070, TASK-6071
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`). Operators and future agents need one page that explains both Antigravity seats
end to end, and the orchestrator page must list the new backend and the cost columns of the seat summary.

---

## Scope

- Create `wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md` from `sdd/templates/techwiki-page.md`: the two seats,
  roster examples (copy from `examples/sdd-coder-mcp.yaml` as landed by TASK-6069), the `google_coding` hook
  preflight, the bridge modes and which one is active (from TASK-6067's Completion Note), the cost provenance /
  coverage vocabulary and the seat aggregation rules, how to run the live suite and the Tier 2 script.
- Update `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`: add the two backends to the "Seat configuration"
  table and the credentials list; document `cost_usd` / `cost_source` / `cost_coverage` in the "Telemetry" section.
- API modules to cover: `parrot.flows.dev_loop.dispatchers.google_antigravity`, `.antigravity_remote`, `.agy_usage`.

**NOT in scope**: `docs/sdd/AGY.md` (TASK-6069); code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md` | CREATE | New techwiki page |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Backend list + cost columns |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md                                  # page template (735 B)
wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md
  :132  "### Seat configuration" (table rows like "| `gemini` | mcp | `google-compat` | `gemini-3.5-flash` | — |" at :141)
  :404  "## Telemetry"
wiki/sdd-tooling/dev_loop/nova-backend.md                       # a sibling backend page to mirror in tone and depth
```

### Does NOT Exist
- ~~`wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md`~~ — created here

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md", "action": "CREATE"},
    {"path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Describe what landed, not the plan: read the merged code and the Completion Notes of TASK-6063 (verdict),
  TASK-6067 (bridge built or not) and TASK-6069 (agy ids).
- State clearly that token-priced costs are estimates covering model tokens only (Google also bills tool usage),
  and that a `partial` seat total is not the billed total.
- Antigravity is development-only — barred from reviewer roles (`JudgeBackend`, CLAUDE.md).

---

## Implementation Blueprint

### Steps (in order)
1. Copy `sdd/templates/techwiki-page.md` to the new path and fill every section.
2. Edit the orchestrator page's two sections.
3. Run the validation command.

### `wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md` (CREATE)
```markdown
<!-- FILL IN: template sections; at least: Overview · Seats (google_antigravity, google_coding) · Roster example ·
     google_coding preflight (hook in the attempt checkout, snap refusal, PARROT_SDD_AGY_UNATTENDED=1) ·
     Bridge modes (remote_sync fail-closed order; local_tools status) · Cost provenance & coverage · Live tests
     (PARROT_TEST_LIVE_ANTIGRAVITY=1) · Tier 2 script · API modules -->
```

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
<!-- in "### Seat configuration" table (after the `gemini` row, :141): add rows for google_antigravity and google_coding -->
<!-- in "## Telemetry" (:404): one paragraph on cost_usd / cost_source / cost_coverage per attempt and per seat;
     link to antigravity-coder-seats.md -->
```

### FILL IN checklist
- [ ] new page content — grounded in merged code and Completion Notes
- [ ] two orchestrator edits

---

## Acceptance Criteria

- [ ] Documentation pages declared in spec §10 exist under `wiki/` (`parrot sdd techwiki check`)
- [ ] Every symbol named in the pages exists in the merged code

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/antigravity-agent-sdd-coder.spec.md --root .`

---

## Test Specification

None (documentation).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6067, TASK-6069, TASK-6070 and TASK-6071 are `done`.
3. Write the pages; run the validation command; commit only the listed files.
4. Close with `parrot sdd task close TASK-6073 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (written by the orchestrator: the engine did not offer this task to a seat while the
operator task TASK-6072 held the current chunk)
**Date**: 2026-12-05
**Notes**: new page `antigravity-coder-seats.md`; two roster rows and a cost paragraph on the orchestrator page.
`parrot sdd techwiki check` ok. The page states that the live runs (TASK-6072) are not yet recorded.

**Deviations from spec**: none
