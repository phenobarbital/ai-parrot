# TASK-6516: Documentation — wiki/architecture/10-observability.md

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6510, TASK-6512, TASK-6514, TASK-6515
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`): update `wiki/architecture/10-observability.md`. Define units,
exact boundaries, null semantics, privacy, sample sanitized summaries, the `TurnPerformanceEvent`
metrics and their labels, the `Server-Timing` header and its limits, and how to correlate app time
with gateway observations. Runs last because it documents symbols created by every other task.

---

## Scope

**Ladder**: R7 · documentation for M1–M4 · est. 0 LOC code

- Add a new section `## 10.6 Per-turn performance summary (FEAT-1037)` after the existing
  `## 10.5 Invoke events carry the turn (question, response, turn id)` section, following the
  structure of `sdd/templates/techwiki-page.md` (Purpose · Public API · Configuration ·
  Usage Examples · Gotchas · Related) as subsections.
- Cover:
  - opt-in `collect_turn_performance = True` (default off) and `on_turn_performance` override;
  - `capture_turn_performance()` for direct callers;
  - boundaries (`direct` vs `agent_talk`: AgentTalk starts before the lease, includes cold setup);
  - every field, its unit (ms / count), `None` = unknown vs `0` = observed absence, `coverage`;
  - phase totals may overlap; `total_ms` is wall time;
  - `TurnPerformanceEvent` → `parrot.agent.turn.duration` / `parrot.agent.turn.phase.duration`, labels
    `parrot.agent.name`, `parrot.turn.boundary|streaming|status|coverage|phase` only;
  - `Server-Timing` on non-streaming AgentTalk responses; absent on streams; never present on a
    gateway-replaced 504 → use the log/metric for timeouts; correlating app time vs gateway time;
  - privacy: no user, session, tenant, prompt, dataset or model identifiers anywhere;
  - Google-only exact generation accounting (Known Shortcut) — other providers report partial;
  - M4 fields require FEAT-1034/FEAT-1035 (dataset snapshots, shared encoder);
  - a sample sanitized summary (the two-call fixture: `{"llm_rounds":2,"tool_rounds":1,"tool_calls":1,"provider_attempts":2}`).
- Public API links use `ref:parrot.observability.turn`, `ref:parrot.bots.abstract`, `ref:parrot.handlers.agent`
  (the spec's `api_modules`).

**NOT in scope**: code changes; other wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/architecture/10-observability.md` | MODIFY | New §10.6 per-turn performance section |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation task; the documented symbols are created by TASK-6509..TASK-6515
```

### Existing Signatures to Use
```text
wiki/architecture/10-observability.md:1    "# 10. Observability — OpenLIT + OpenTelemetry"  (occurrences: 1)
wiki/architecture/10-observability.md:166  "## 10.5 Invoke events carry the turn (question, response, turn id)"
sdd/templates/techwiki-page.md             page template (Purpose / Public API / Configuration & Parameters / Usage Examples / Gotchas / Related)
```

### Does NOT Exist
- ~~`wiki/architecture/turn-performance.md`~~ — do not create a new page; the spec names only `10-observability.md`.
- ~~a `## 10.6` section~~ — the page currently ends its numbered sections at 10.5 (verify with `grep -n '^## 10\.' wiki/architecture/10-observability.md`; if 10.6 exists by then, use the next free number).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/architecture/10-observability.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the implemented code of TASK-6509..6515 in the worktree — *why*: document what shipped, not the plan.
2. Insert the section after §10.5's last subsection — *why*: keeps numbering and the invoke-event narrative together.
3. Run the techwiki check — *why*: AC6.

### `wiki/architecture/10-observability.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF '# 10. Observability — OpenLIT + OpenTelemetry' wiki/architecture/10-observability.md) -->
<!-- INSERT after the last line of section 10.5 (before the next "## " heading or EOF) -->
## 10.6 Per-turn performance summary (FEAT-1037)

### Purpose
<!-- FILL IN: one paragraph — why (the 504 investigation), what a summary is, opt-in -->

### Public API
- [`TurnPerformanceMetrics`](ref:parrot.observability.turn) — frozen per-turn summary
- [`capture_turn_performance`](ref:parrot.observability.turn) — own or borrow a turn measurement
- [`AbstractBot.collect_turn_performance`](ref:parrot.bots.abstract) — opt-in flag (default False)
- [`AgentTalk`](ref:parrot.handlers.agent) — `agent_talk` boundary and `Server-Timing`

### Configuration & Parameters
<!-- FILL IN: field table (name | unit | meaning | null vs 0), boundaries, coverage -->

### Usage Examples
<!-- FILL IN: enabling on an agent; overriding on_turn_performance; capture_turn_performance in a script;
     sample summary JSON; sample Server-Timing header; PromQL for parrot_agent_turn_duration -->

### Gotchas
<!-- FILL IN: overlap of phases; 504 never carries the header; streams carry no header; provider coverage;
     M4 fields need FEAT-1034/1035; no identifiers anywhere -->

### Related
- [10.5 Invoke events](#105-invoke-events-carry-the-turn-question-response-turn-id)
```

### FILL IN checklist
- [ ] every subsection body, grounded in the merged code

---

## Acceptance Criteria

- [ ] §10 page passes `parrot sdd techwiki check` (AC6)
- [ ] Every field, label and the `Server-Timing` limits are documented as implemented

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/agent-turn-performance-metrics.spec.md --root .`

---

## Test Specification

Documentation task — validated by `parrot sdd techwiki check`.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6510, 6512, 6514 and 6515 are `done`.
2. Mark in-progress; write the section from the merged code.
3. Run the validation command; commit only the wiki file.
4. `parrot sdd task close TASK-6516 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6516
- Feature: agent-turn-performance-metrics
- Implementation SHA: 8a982984996707bbb09a502c4df8faf2c54ad54a
- Closed at (UTC): 2026-12-17T00:21:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 1 · Duration: 152s · Tokens: 1913095/10100 |
