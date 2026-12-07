# TASK-6053: Ergo seat, price and catalog entry (gated)

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6052
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6 — "code seat de sdd-coder" and "agregarlo al toolkits config". Ergo ships as a
**plain** seat (never in `complexity.strong_models`), on `backend: nova` with model
`global.amazon.ergo-1.0`, which TASK-6048 routes to bedrock-runtime.

**Gate (AC13).** Read `benchmarks/coder_seat_compare/results/results.json` first. Only when the
`ergo` score has `"deterministic_pass": true` does this task change any file. Otherwise close it as
`done-with-issues`, citing the report, and change nothing.

---

## Scope

**Ladder**: R6 · seat is pure config (sdd-coder.yaml:25), price table (aws.bedrock.json:20), console list (catalog.py:357) · est. 8 LOC

- Add the Ergo seat line after the qwen seat in the template and in `examples/sdd-coder-mcp.yaml`.
- Add the Ergo row to the wiki seat table.
- Price `global.amazon.ergo-1.0` at $1.00 in / $3.00 out per 1M tokens.
- Append the id to the nova model list in `catalog.py`.
- Add the id to `test_price_coverage.py`'s `priced` list.

**NOT in scope**: `complexity.strong_models`; the operator-local `.parrot/mcp-toolkits.yaml`
(the operator adds the line by hand — TASK-6054 documents it); the other wiki prose (TASK-6054).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | MODIFY | seat line |
| `examples/sdd-coder-mcp.yaml` | MODIFY | seat line |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | seat table row |
| `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json` | MODIFY | price row |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | MODIFY | nova model list |
| `tests/sdd_scripts/test_price_coverage.py` | MODIFY | priced list |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.observability.cost.calculator import CostCalculator   # verified: tests/sdd_scripts/test_price_coverage.py (inside the test)
```

### Existing Signatures to Use
```text
sdd-coder.yaml:25        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}
examples/sdd-coder-mcp.yaml:64   (same line)
sdd-coder-orchestrator.md:140    | `qwen` | mcp | `nova` | `qwen.qwen3-coder-480b-a35b-instruct` | — |
aws.bedrock.json:20-23   "qwen.qwen3-coder-480b-a35b-instruct": { "input_per_1m": 0.45, "output_per_1m": 1.8 }  (last entry)
catalog.py:339-359       BackendInfo(id="nova", ..., models=( ..., "qwen.qwen3-coder-480b-a35b-v1:0", "gpt-5.6-sol", ))  — append-only
test_price_coverage.py:71        ("aws.bedrock", "qwen.qwen3-coder-480b-a35b-instruct"),
test_roster.py:462       only asserts >= 2 non-native strong seats — a plain seat cannot break it
```

### Does NOT Exist
- ~~a `gpt-5.6-luna` seat in the shipped template~~ — only in the operator-local roster.
- ~~a test asserting the exact nova catalog tuple~~ — `test_catalog.py` has no nova assertion.
- ~~a `us.amazon.ergo-1.0` price row~~ — deferred (spec §1).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml", "action": "MODIFY"},
    {"path": "examples/sdd-coder-mcp.yaml", "action": "MODIFY"},
    {"path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_price_coverage.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the gate in `results.json` — *why*: AC13 is "if and only if". If false: close
   `done-with-issues`, Completion Note cites the report, no file changes, stop here.
2. Apply the six edits below — *why*: AC13/AC14.
3. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` (MODIFY)
```yaml
# occurrences: 1 (verified: grep -c '        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}' sdd-coder.yaml)
# AFTER — insert below that line (sdd-coder.yaml:25). NOT added to complexity.strong_models.
        - {label: ergo,        kind: mcp,    backend: nova,          model: global.amazon.ergo-1.0}
```

### `examples/sdd-coder-mcp.yaml` (MODIFY)
```yaml
# occurrences: 1 (same anchor, examples/sdd-coder-mcp.yaml:64)
        - {label: ergo,        kind: mcp,    backend: nova,          model: global.amazon.ergo-1.0}
```

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '| `qwen` | mcp | `nova` | `qwen.qwen3-coder-480b-a35b-instruct` | — |') — AFTER line 140 -->
| `ergo` | mcp | `nova` | `global.amazon.ergo-1.0` | — |
```

### `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json` (MODIFY)
```json
// occurrences: 1 (verified: grep -c '      "output_per_1m": 1.8' aws.bedrock.json) — the qwen entry, last in "models"
// REPLACE the qwen entry's closing `    }` (line 23) with `    },` and add after it:
    "global.amazon.ergo-1.0": {
      "input_per_1m": 1.0,
      "output_per_1m": 3.0
    }
```
**Why**: price from the AWS Ergo 1.0 model card (global profile). The file must still parse as JSON.

### `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            "gpt-5.6-sol",' catalog.py)
# AFTER — insert below `            "gpt-5.6-sol",` (catalog.py:358), the last entry of the nova tuple (append-only)
            # FEAT-964 addition (append-only): Amazon Ergo 1.0, served on the bedrock-runtime
            # OpenAI-compatible route, not on bedrock-mantle.
            "global.amazon.ergo-1.0",
```

### `tests/sdd_scripts/test_price_coverage.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        ("aws.bedrock", "qwen.qwen3-coder-480b-a35b-instruct"),' test_price_coverage.py)
# AFTER — insert below that line (test_price_coverage.py:71)
        ("aws.bedrock", "global.amazon.ergo-1.0"),
```

### FILL IN checklist
- [ ] Gate checked and quoted in the Completion Note.

---

## Acceptance Criteria

- [ ] AC13: the seat is in the template, the example and the wiki table, and absent from `complexity.strong_models`, iff the gate is true.
- [ ] AC14: `aws.bedrock.json` prices the id at 1.0 / 3.0; `catalog.py` lists it; `test_price_coverage.py` covers it.
- [ ] Validation Commands pass.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_price_coverage.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`

---

## Test Specification

The extended `test_bundled_tables_price_the_published_roster_models` is the test.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6052 is `done` and read its gate.
2. Gate false → `done-with-issues`, no edits. Gate true → apply the edits, run the Validation Commands
   with `PYTHONPATH=packages/ai-parrot/src`, commit only the six files.
3. Close the task; fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker
**Date**: 2026-12-05
**Gate read**: false (results.json: tests 2/61)
**Notes**: AC13 keeps the seat out, so none of the six files was changed (AC14 applies only when the seat ships).
See `benchmarks/coder_seat_compare/results/report.md`.

**Deviations from spec**: catalog anchor is `"gpt-5.6-sol",` (catalog.py:358), the last entry of the same tuple the spec cites at :357.

**Re-run 2026-12-07 — gate true, seat shipped** (operator request, after spec revision 2026-12-07 (b)):
- **Gate read**: true (results.json at 2d4e890f3b: ergo tests 109/109, lint clean, `deterministic_pass: true`).
- The six edits applied in 10d9f25516, with the revised id `us.amazon.ergo-1.0` instead of the blueprint's
  `global.amazon.ergo-1.0` (spec revision 2026-12-07: the project key allows only the `us.` profile).
- Price: `us.amazon.ergo-1.0` at $1.10 in / $3.30 out per 1M tokens (US cross-Region rate on the AWS model card),
  not the blueprint's global $1.00 / $3.00; the spec's deferred `us.` price row is triggered by the seat's profile.
- Not in `complexity.strong_models`. The operator-local `.parrot/mcp-toolkits.yaml` is not touched.
- **Deviations**: also updated the Ergo prose in `wiki/sdd-tooling/dev_loop/nova-backend.md` and the "not shipped"
  line in `sdd-coder-orchestrator.md` (TASK-6054's text was written for gate false and would now be wrong).
- Validation: `test_price_coverage.py` + `test_roster.py` 117 passed; the 14 test files that read the template,
  example, catalog or price table: 406 passed.
