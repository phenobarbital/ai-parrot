# TASK-6054: Documentation — nova-backend.md, sdd-coder-orchestrator.md

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6048, TASK-6053
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`). The `nova` backend now has two surfaces; operators need to know
which models go where, the Ergo rules (no temperature, output floor), and the line to add to their
git-ignored `.parrot/mcp-toolkits.yaml`, which no template change updates.

---

## Scope

- Update `wiki/sdd-tooling/dev_loop/nova-backend.md`: a section on the bedrock-runtime route, a row
  in the curated-model table, and a note in the config-keys table.
- Update `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`: one sentence pointing to the new
  nova-backend section, next to the seat table. The Ergo **row** itself belongs to TASK-6053; check it
  is present (gate true) or absent (gate false) and write the sentence accordingly.

**NOT in scope**: code; the seat row (TASK-6053); syncing the rest of the stale seat table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/nova-backend.md` | MODIFY | Ergo / bedrock-runtime route |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | pointer sentence |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only.
```

### Existing Signatures to Use
```text
wiki/sdd-tooling/dev_loop/nova-backend.md (157 lines) headings:
  5   # Dev-loop `nova` backend (AWS Bedrock)
  18  ## The three seats
  42  ### Curated model ids (verified against the Bedrock model cards)
  60  ## Enabling the dev seat
  84  ## Credentials — two paths
  101 ## Config keys (`conf.py`)
Symbols to document (TASK-6048): RUNTIME_OPENAI_MODELS, FIXED_TEMPERATURE_MODELS,
  MODEL_MIN_OUTPUT_TOKENS, bare_model_id (parrot.flows.dev_loop.models.nova);
  NovaCodeDispatcher._resolve_base_url (parrot.flows.dev_loop.dispatchers.nova).
Route: https://bedrock-runtime.<DEV_LOOP_NOVA_MANTLE_REGION>.amazonaws.com/openai/v1, bearer AWS_NOVA_API_KEY.
Operator line: - {label: ergo, kind: mcp, backend: nova, model: global.amazon.ergo-1.0}
Template: sdd/templates/techwiki-page.md
```

### Does NOT Exist
- ~~Ergo on bedrock-mantle~~ — do not document it there.
- ~~a separate config key for the runtime URL~~ — it reuses `DEV_LOOP_NOVA_MANTLE_REGION` (Known Shortcut).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/dev_loop/nova-backend.md", "action": "MODIFY"},
    {"path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read TASK-6052's Completion Note (gate) and TASK-6053's outcome — *why*: the docs must match what shipped.
2. Edit `nova-backend.md` — *why*: the two-surface rule is new behaviour operators must know.
3. Edit `sdd-coder-orchestrator.md`.
4. Run the Validation Command.

### `wiki/sdd-tooling/dev_loop/nova-backend.md` (MODIFY)
```markdown
<!-- AFTER the "### Curated model ids" table (ends before line 60, "## Enabling the dev seat"): add a row -->
| Amazon Ergo 1.0 | `global.amazon.ergo-1.0` | bedrock-runtime route only (not on mantle); no temperature; >= 8,192 output tokens |

<!-- New section, inserted before "## Credentials — two paths" (line 84) -->
## Two surfaces: bedrock-mantle and bedrock-runtime (FEAT-964)

<!-- FILL IN: 1–2 paragraphs: the dev seat picks the endpoint per model — ids in
     RUNTIME_OPENAI_MODELS go to bedrock-runtime's OpenAI-compatible route, every other id stays on
     bedrock-mantle; DEV_LOOP_NOVA_MANTLE_BASE_URL overrides only the mantle URL; the runtime route
     takes its region from DEV_LOOP_NOVA_MANTLE_REGION. Ergo rules: temperature never sent
     (FIXED_TEMPERATURE_MODELS, HTTP 400 otherwise); max_tokens raised to MODEL_MIN_OUTPUT_TOKENS
     (8,192). Operator step: add the ergo line to .parrot/mcp-toolkits.yaml by hand (seeded files are
     not re-synced). Link the benchmark report benchmarks/coder_seat_compare/results/report.md. -->

<!-- In "## Config keys": extend the DEV_LOOP_NOVA_MANTLE_REGION row's "Used by" with
     "also the bedrock-runtime route for RUNTIME_OPENAI_MODELS (Ergo)" -->
```

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
<!-- Directly below the seat table (after the last table row near line 143): -->
<!-- FILL IN: one sentence — gate true: "The `ergo` seat runs on the nova backend's bedrock-runtime
     route; see nova-backend.md § Two surfaces." Gate false: "Amazon Ergo was evaluated and not shipped
     as a seat; see benchmarks/coder_seat_compare/results/report.md." -->
```

### FILL IN checklist
- [ ] nova-backend.md section text.
- [ ] orchestrator sentence matching the gate.

---

## Acceptance Criteria

- [ ] AC16: both pages updated; `parrot sdd techwiki check` passes.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/amazon-ergo-code-seat.spec.md --root .`

---

## Test Specification

None — documentation.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6048 and TASK-6053 are `done` (or `done-with-issues`).
2. Edit the two pages; run the Validation Command; commit only the two files; close the task.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (written by hand, with the user's approval)
**Date**: 2026-12-05
**Notes**: Both pages updated (e7e358a5cd); `parrot sdd techwiki check` reports `Docs: required — ok`.

**Deviations from spec**:
- Not dispatched to a coder: the engine refused it (`task_not_in_plan`) because it does not treat TASK-6053's
  `done-with-issues` as satisfying the dependency (issue:3f8642ed541c).
- Gate false, so the blueprint's operator step (add the `ergo` line to `.parrot/mcp-toolkits.yaml`) is replaced
  by a statement that the seat did not ship and there is no line to add.
- Also corrected the nearby sentence that limited the dev seat to `bedrock-mantle`.
