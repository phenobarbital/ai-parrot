# TASK-6675: Expose a read-only journal to AgentTalk

**Feature**: FEAT-1058 — AgentTalk outcomes, session identity and journal ingress
**Spec**: `sdd/specs/handlers-agent-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6674
**Assigned-to**: unassigned
**Discovered-from**: `issue:d09868c305b0`

## Context

- HITL audit: BaseBot self-call forwarding and AgentTalk reading private agent._hitl_journal

## Scope

Expose a read-only journal to AgentTalk. TASK-6674 also modifies handlers/agent.py. Serialize these overlapping writers. Restrict the work to the acceptance cases here. Preserve authorization, request ownership,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | BaseBot.bind_hitl_journal |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | AgentTalk.post |
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | MODIFY | test_hitl_journal_reentry_routes_once |

## Codebase Contract

### Verified Imports

BaseBot imports Optional and HitlEventJournal already. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

No public journal accessor exists yet.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.bind_hitl_journal",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post",
    "sym:packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py#test_hitl_journal_reentry_routes_once"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)

```python
# BaseBot.bind_hitl_journal L268, 1 occurrence(s)
def bind_hitl_journal(self, journal: HitlEventJournal) -> None:
```

Add a read-only hitl_journal property returning Optional[HitlEventJournal] via getattr(self, '_hitl_journal', None). Preserve bind_hitl_journal storage.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# AgentTalk.post L2329, 1 occurrence(s)
async def post(self):
```

Read getattr(agent, 'hitl_journal', None) for ingress. Preserve journal-free bots and resume exclusions.

### `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` (MODIFY)

```python
# test_hitl_journal_reentry_routes_once L242, 1 occurrence(s)
async def test_hitl_journal_reentry_routes_once() -> None:
```

Assert the accessor before and after binding. Exercise normal and nested ingress, cancellation and stream closure with the recording journal.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] AgentTalk consumes a public read-only journal. Unbound bots work unchanged.
- [ ] Bound ingress produces one audit scope and retains existing identity.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6675
- Feature: handlers-agent-tech-debt
- Implementation SHA: 108364e9d39a73db6887f0eb0037a1705b27eaee
- Closed at (UTC): 2026-12-19T23:12:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 374s · Tokens: 3951233 in / 41844 out |
