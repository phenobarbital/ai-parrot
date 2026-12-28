# TASK-6673: Normalize DataFrame labels without losing values

**Feature**: FEAT-1058 — AgentTalk outcomes, session identity and journal ingress
**Spec**: `sdd/specs/handlers-agent-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6672
**Assigned-to**: unassigned
**Discovered-from**: `issue:ee4b6964ed5e`

## Context

- Stream data: DataFrame with non-string column labels is reported not_serializable

## Scope

Normalize DataFrame labels without losing values. TASK-6672 also modifies handlers/agent.py. Serialize these overlapping writers. Restrict the work to the acceptance cases here. Preserve authorization, request ownership,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | _stream_data_payload |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | test_stream_data_dataframe_becomes_records, test_stream_unserializable_data_is_omitted |

## Codebase Contract

### Verified Imports

Agent handler imports pandas as pd and json_encoder. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

JSON keys cannot preserve collisions after string conversion.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_stream_data_payload",
    "sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py#test_stream_data_dataframe_becomes_records",
    "sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py#test_stream_unserializable_data_is_omitted"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# _stream_data_payload L162, 1 occurrence(s)
def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:
```

Build a frame view with string column labels before conversion to records. Detect duplicate normalized names before conversion and use the existing omission fallback on collision. Preserve the original frame and trial encoding.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)

```python
# test_stream_data_dataframe_becomes_records L1027, 1 occurrence(s)
async def test_stream_data_dataframe_becomes_records(monkeypatch: pytest.MonkeyPatch) -> None:
# test_stream_unserializable_data_is_omitted L1064, 1 occurrence(s)
async def test_stream_unserializable_data_is_omitted(monkeypatch: pytest.MonkeyPatch) -> None:
```

Cover integers and mixed labels in both framings. Include colliding 1 and string 1, original-column immutability and an unsupported value.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] Unique labels serialize as strings with original row values in both formats.
- [ ] Collisions and unsupported values omit data explicitly without mutating input.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6673
- Feature: handlers-agent-tech-debt
- Implementation SHA: a52283dbba0b31bbe9226502efe27567e6ab34cf
- Closed at (UTC): 2026-12-19T22:43:40+00:00
- Fix commits: a52283dbba0b31bbe9226502efe27567e6ab34cf

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 196s · Tokens: 880601 in / 4195 out |
