# TASK-6554: Show escalations in the sdd-worker prompts

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6552, TASK-6553
**Assigned-to**: unassigned

---

## Context

Spec §2 "Escalation (G5)". The user asked for a clear warning. Only the `.claude` and `.agents` copies drive the engine. Covers the prompt half of AC17.

---

## Scope

**Ladder**: R7 · reuses the existing result table and summary block of `sdd-worker` · est. 0 LOC

- Print the warning when a result has an escalated attempt, and list escalations with their count in the final summary.
- Correct the FEAT-987 wording about plain-seat retries.
- Regenerate the packaged copies.

**NOT in scope**: `.agent/agents/sdd-worker/agent.md` and `.codex/agents/sdd-worker.toml` (they do not drive the engine); the wiki page (TASK-6556).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-worker.md` | MODIFY | Warning, summary, retry wording |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | Same text for Antigravity |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | Regenerated |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
None: this task edits prose only.

### Existing Signatures to Use
- `.claude/agents/sdd-worker.md:461` — `   - ``fidelity_violation`` → treat as` (1 occurrence); `:468` — the `standard_seat_unavailable` block; `:838` — the `haiku(native)` row of the summary.
- `.agents/agents/sdd-worker/agent.md:449` — same `fidelity_violation` bullet; `:830` — same summary row.
- `scripts/sdd/check_asset_sync.py --write` regenerates `_assets`; `--check` verifies it.

### Does NOT Exist
- ~~an escalation counter in `SeatUsageSummary`~~ — count attempts whose `escalated_from` is not empty.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Never edit `_assets` by hand.
- `.claude/` and `.agents/` can be read-only to a sandboxed seat. If an edit is denied, stop and report it: the host operator applies it.
- Keep the text equal in both prompts.

---

## Implementation Blueprint

### Steps (in order)
1. Edit both prompts.
2. Run `python scripts/sdd/check_asset_sync.py --write`, then `--check`.
3. Run the prompt tests.

### Both prompts (MODIFY)
```markdown
<!-- BEFORE the `fidelity_violation` bullet -->
   - Any attempt with a non-empty `escalated_from` (FEAT-1040) → a plain seat failed this `standard` task and the engine
     sent it to a strong seat. Print at once, whatever the outcome:
     `⚠️ ESCALATED <task>: <escalated_from> failed (<reason>) → <seat_label>`. The reason is the previous attempt's `error`.
```
```markdown
<!-- summary block, AFTER the `haiku(native)` row -->

   Escalations (plain → strong): <N>
     ⚠️ TASK-<NNN>: <plain seat> failed (<reason>) → <strong seat>   (one line each; "none" when N is 0)
```
### `.claude/agents/sdd-worker.md` only
Two FEAT-987 passages are now wrong. In the `standard_seat_unavailable` bullet, "Strong seats serve only complex and unknown tasks" holds for a first attempt; the engine itself escalates after one plain failure, and a `failed` result ending in `standard_seat_unavailable: no eligible retry seat` means that no strong MCP seat was available. In the `retry_native` bullet, replace "when its plain retry seats run out" with "when no strong MCP seat is left".

### FILL IN checklist
- [ ] exact wording of the two corrected passages — bounded by AC13, AC14 and AC16 of the spec.

---

## Acceptance Criteria

- [ ] AC17 (prompts) — both copies print the warning and list escalations with their count in the final summary.
- [ ] The worker is still told never to dispatch a standard task on a strong seat itself.
- [ ] `python scripts/sdd/check_asset_sync.py --check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_agy_worker_prompt.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

No new test: the listed modules already protect both prompts and the packaged copies.

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6554
- Feature: sdd-complexity-blast-scope
- Implementation SHA: c2342a509bb6a3caa1a2206fdff1813693d2bbc7
- Closed at (UTC): 2026-12-17T00:33:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 151.4s · Tokens: 1043768/4092 |
