# TASK-6101: Documentation — wiki/server/agenttalk-streaming.md (M3)

**Feature**: FEAT-970 — AgentTalk streamed message carries `data`
**Spec**: `sdd/specs/agenttalk-stream-data.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6099, TASK-6100
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`). Document the two new optional envelope keys and the data-fill
rule on the existing AgentTalk streaming page.

---

## Scope

**Ladder**: R6 · reuses `wiki/server/agenttalk-streaming.md` · est. ~0 LOC

- Add `data` (any JSON value, optional) and `data_omitted` (string, optional) to the envelope key
  list of the chunked body grammar (after `a2ui_envelope`, line 85) and to the SSE `message` row
  (line 131).
- Add one paragraph: where `data` comes from (agent sets it, or the last successful tool result when
  `return_sources` is true), the DataFrame → records and Pydantic → JSON dump conversions,
  `data_omitted: "not_serializable"` when it cannot be encoded, and that `data` is not scanned by
  guardrails.

**NOT in scope**: any code change; other wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/agenttalk-streaming.md` | MODIFY | document `data` / `data_omitted` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None (documentation only).

### Existing Signatures to Use
```text
wiki/server/agenttalk-streaming.md:85   "   - `a2ui_envelope` (object, optional)"
wiki/server/agenttalk-streaming.md:131  "| `message` | the envelope dict (same keys as chunked mode) | once, after the last `chunk` and the last `tool_event` |"
```
Symbols documented: `_stream_data_payload` (TASK-6099, `handlers/agent.py`), the `ask_stream` fill
(TASK-6100, `bots/base.py`).

### Does NOT Exist
- ~~a `data` SSE event~~ — `data` lives inside the `message` envelope only.
- ~~`"data": null`~~ — the key is omitted when there is no data (spec Q1).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/server/agenttalk-streaming.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the two list entries after line 85 — *why*: spec §10 fixes the location.
2. Add the paragraph after the key list — *why*: spec §10 required content.
3. Run `parrot sdd techwiki check` — *why*: AC11.

### `wiki/server/agenttalk-streaming.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'a2ui_envelope. (object, optional)' wiki/server/agenttalk-streaming.md) -->
<!-- AFTER — insert below "   - `a2ui_envelope` (object, optional)" (verified: agenttalk-streaming.md:85) -->
   - `data` (any JSON value, optional — only when the turn has data)
   - `data_omitted` (string, optional — `"not_serializable"` when the turn had data that could not be encoded)
```
<!-- FILL IN: the explanatory paragraph (spec §10) and, if the SSE `message` row needs it, a note that the keys are the same as chunked mode -->

### FILL IN checklist
- [ ] paragraph — bounded by spec §10 content list

---

## Acceptance Criteria

- [ ] AC11: both keys documented; `parrot sdd techwiki check --spec sdd/specs/agenttalk-stream-data.spec.md --root .` passes.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

Also run the documentation check: parrot sdd techwiki check --spec sdd/specs/agenttalk-stream-data.spec.md --root .

---

## Agent Instructions

Standard. Close with `parrot sdd task close TASK-6101 agenttalk-stream-data verified`.

---

## Completion Note

Added `data` / `data_omitted` to the chunked envelope key list and one paragraph on origin, conversions, omission and guardrails; the SSE `message` row already says it carries the same keys as chunked mode. `parrot sdd techwiki check` -> Docs: required — ok. SSE test file 73 passed.
