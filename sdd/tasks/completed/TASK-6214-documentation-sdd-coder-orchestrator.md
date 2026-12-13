# TASK-6214: Documentation — wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md

**Feature**: FEAT-987 — Strong models are strong-only in the sdd-coder roster
**Spec**: `sdd/specs/strong-only-seats.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6212, TASK-6213
**Assigned-to**: unassigned

---

## Context

Spec §10 and §3 Module 4 (wiki part). The orchestrator page still says strong models are an allowlist for complex
tasks while standard tasks use the whole roster, and its seat table and strong-candidate list predate the owner's
split. This task brings the page in line with the code (TASK-6211, TASK-6212) and the shipped roster (TASK-6213).

---

## Scope

**Ladder**: R6 · reuses the wiki seat table (`wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:138`) · est. 30 lines of prose

- Update the seat table to the shipped template's roster.
- Update the Complexity Routing section: strong models are exclusive; plain seats serve only standard tasks.
- Document `standard_seat_unavailable` and the "only strong seats" roster warning.
- Update the `strong_models` YAML example and every sentence naming `gpt-5.6-terra` or `sonnet-5` as strong.

**NOT in scope**: any code or YAML; other wiki pages; `wiki/sdd-tooling/dev_loop/nova-backend.md`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | seat table, complexity routing, error code |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — documentation only.

### Existing Signatures to Use
```text
wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md
  line 138   | label | kind | backend | model | fallback_model |          (seat table header)
  line 140   | `qwen` | mcp | `nova` | `qwen.qwen3-coder-480b-a35b-instruct` | — |
  line 143   | `antigravity` | mcp | `google_antigravity` | `gemini-4-neon` | — |
  line 144   | `agy` | mcp | `google_coding` | `gemini-4-neon-high` | — |
  line 148   `ergo` (Amazon Ergo 1.0) is a plain seat, never in `complexity.strong_models`. ...
  line 262   ## Complexity Routing (FEAT-561)
  line 266   strong-model candidates (`gpt-5.6-terra` or `sonnet-5`); standard tasks use the configured
  line 293   Unknown tasks also require strong-model candidates until evidence is available.
  line 304   - Retries and fallbacks preserve the strong-model restriction: a failed strong coder ...
  line 314   `ComplexityPolicy.strong_models: Tuple[StrongModelIdentity, ...]`
  line 321     strong_models:                                              (YAML example)
  line 388   TASK-002: standard (... ) → [qwen, gemini]                    (plan example)
  line 392-393 strong-model candidate gpt-5.6-terra / sonnet-5 unavailable (plan example)
```
Facts to document (from the feature's code, after TASK-6211 / TASK-6212 / TASK-6213):
- `is_strong_seat(seat, policy)` in `parrot.flows.dev_loop.sdd_coder.roster`: exact `(backend, model)` match,
  `backend="native"` for native seats.
- `eligible_seats`: standard → plain seats; complex / unknown → strong seats.
- Error code `standard_seat_unavailable`: a standard task with no plain seat (plan routing block; dispatch and
  native-preparation refusal).
- Roster warning: `Roster has only strong seats; every standard task will block at admission.`
- Shipped strong seats: `gpt-5.6-sol`, `kimi-k3` (`nova` / `moonshotai.kimi-k3`), `agy` (`google_coding` /
  `gemini-4-neon-high`), `opus` (native). Plain: `qwen` (`qwen.qwen3-coder-next`), `ergo`, `minimax`
  (`minimax.minimax-m2.5`), `gemini`, `codex-spark`, `gpt-5.6-terra`, `haiku`, `sonnet`.

### Does NOT Exist
- ~~a `strong_only` seat flag~~ — rejected design; do not document it.
- ~~`gpt-5.6-luna` in the shipped roster~~ — it is a plain model and is not shipped.
- ~~a cost / price field on seats~~ — not implemented.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Before writing, read the merged template (`packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`)
  and copy the seat rows from it; the table must match it exactly.
- Keep the page's existing structure and front matter; edit in place. Do not add a new page.
- State the behaviour change plainly: a roster with a non-empty `strong_models` stops using its strong seats for
  standard tasks.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged template and the page — *why*: the table is copied from the template, not from this task.
2. Rewrite the seat table — *why*: it is the page's statement of what ships.
3. Rewrite the Complexity Routing rule and its examples — *why*: it still describes the allowlist-only rule.
4. Add the error code and the warning — *why*: operators meet them in `coder_plan` output.
5. Run the techwiki check.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '^| label | kind | backend | model | fallback_model |' <page>) -->
<!-- REPLACE the table that starts at line 138 WITH one that has a `role` column: -->
| label | kind | backend | model | fallback_model | role |
|---|---|---|---|---|---|
| `qwen` | mcp | `nova` | `qwen.qwen3-coder-next` | — | plain |
<!-- FILL IN: one row per seat of the merged template, in template order; role is `strong` for a seat whose
     (backend, model) is under complexity.strong_models, `plain` otherwise. Keep each seat's existing
     fallback_model cell (for example codex-spark → gpt-5.3-codex). Bounded by spec AC11. -->
```
```markdown
<!-- occurrences: 1 (verified: grep -c '^## Complexity Routing (FEAT-561)' <page>) -->
<!-- AFTER the opening paragraph of `## Complexity Routing (FEAT-561)` (line 262), REPLACE the sentence ending
     "standard tasks use the configured roster rotation." so the paragraph states: -->
The classification drives model eligibility in both directions (FEAT-987): **complex** and **unknown** tasks run
only on *strong seats* — seats whose exact `(backend, model)` is listed under `complexity.strong_models` — and
**standard** tasks run only on the remaining *plain seats*. A strong seat never receives a standard task, so an
expensive thinking model is not spent on a lint fix or a test run.
<!-- FILL IN: add a short subsection "Strong seats are exclusive (FEAT-987)" covering: the rule above; that an
     empty strong_models keeps every seat available to standard tasks; the error code
     `standard_seat_unavailable` (planning block, dispatch refusal, native-preparation refusal); the roster
     warning text; and the behaviour change for existing rosters. Update the YAML example at line 321 and the
     plan example at lines 388-393 to the shipped strong models. Bounded by spec §2 Overview and AC11. -->
```
**Why**: the table and the routing paragraph are the two places a reader learns which seat does what. The line
at 148 about `ergo` being a plain seat stays true; keep it.

### FILL IN checklist
- [ ] Seat table rows — copied from the merged template; bounded by AC11.
- [ ] "Strong seats are exclusive (FEAT-987)" subsection — bounded by spec §2 Overview.
- [ ] `strong_models` YAML example and plan example — shipped strong models only.
- [ ] Every remaining mention of `gpt-5.6-terra` or `sonnet-5` as a strong candidate — corrected.

---

## Acceptance Criteria

- [ ] The seat table matches the shipped template seat for seat (spec AC11).
- [ ] The page states that strong models are exclusive and documents `standard_seat_unavailable`.
- [ ] No sentence still presents `gpt-5.6-terra` or `sonnet-5` as a strong model.
- [ ] `parrot sdd techwiki check --spec sdd/specs/strong-only-seats.spec.md --root .` passes.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/strong-only-seats.spec.md --root .`

---

## Test Specification

No code tests; the techwiki check is the gate.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug strong-only-seats --feature-id FEAT-987`).
2. Confirm TASK-6212 and TASK-6213 are `done` in `sdd/tasks/index/strong-only-seats.json`.
3. Read the merged template before editing the table.
4. Implement from the blueprint; complete every FILL IN marker.
5. Run the Validation Command.
6. Commit only the file this task lists.

---

## Completion Note


- Task: TASK-6214
- Feature: strong-only-seats
- Implementation SHA: 1f9124284ed5b8a98df27ad1329ab589977c0cdb
- Closed at (UTC): 2026-12-08T01:20:00+00:00
- Fix commits: 1f9124284ed5b8a98df27ad1329ab589977c0cdb

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:e78bfe3fcb9ee3d650ce577e (3 doc defects, fixed in 1f9124284e) |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 2 (attempt 1 on kimi-k3 failed: model not found, 404) · Duration: 78.2s · Tokens: 946157/5077 |
