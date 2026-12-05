# TASK-6124: Handlers drop a client-supplied `persist_turn` + memory wiki section

**Feature**: FEAT-975 — `persist_turn` flag and host-authorized session identity
**Spec**: `sdd/specs/agent-persist-turn-flag.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6123
**Assigned-to**: unassigned

---

## Context

Spec Part A, Modules 3 and 4 (Worktree Strategy T2). AgentTalk and ChatHandler forward the raw
request body to the bot as `**data`; once TASK-6123 makes `persist_turn` a real parameter, a body
`{"query": "…", "persist_turn": false}` would create an off-the-record turn (G5). Both handlers
already drop a client-supplied `tenant`; `persist_turn` is dropped right next to it, but on **key
presence** (so `null` also warns) — spec §2 "HTTP exposure", Q5 (strip + warn, no 400). The task
also documents the flag in `wiki/memory/durable-conversation-memory.md` (spec §10).

---

## Scope

**Ladder (M3)**: R6 · reuses the existing tenant drop (`handlers/agent.py:2493`, `handlers/chat.py:456`) · est. ~8 LOC
**Ladder (M4)**: R6 · reuses `wiki/memory/durable-conversation-memory.md` (exists) · est. ~0 LOC (docs)

- AgentTalk `_post_with_agent`: after the FEAT-707 tenant drop, pop `persist_turn` when the key is
  present and log the M3 warning.
- ChatHandler `post`: same, after its tenant drop.
- Create `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py` with the
  three M3 rows of spec §4 (server table).
- Add the section `## Suppressing a turn (persist_turn=False)` to the memory wiki page (§10 content).
- Prove mutations X7a, X7b, X8a, X8b (AC13 for this task's rows).

**NOT in scope**: the bot gate (TASK-6123); the `authorized_identity` dispatcher strip and the
`session` forbidden-method entry (TASK-6126 — different hunks of the same two handler files); a
strip of `authorized_identity` on the ask/stream body (spec Q9: NOT stripped there); an HTTP 400.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `persist_turn` key-presence pop + warning after the tenant drop |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY | same, after ChatHandler's tenant drop |
| `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py` | CREATE | spec §4 server rows (M3) |
| `wiki/memory/durable-conversation-memory.md` | MODIFY | new section before `## Typed storage errors` |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `3a6110b9f8`: anchors and counts identical to spec §6 — no drift.

### Verified Imports
```python
# server tests (tests/handlers/__init__.py exists → relative imports work)
from .test_request_tenant_binding import _chat_handler, _unwrap        # :87, :80
from .test_dataset_context_profiles import _pandas_agent, _post_talk   # :179, :209
from .test_agenttalk_sse_stream import _Bot, _post_handler, agent_module   # _Bot :101, _post_handler :185; precedent test_agenttalk_stream_failures.py:17-26
from parrot.handlers.chat import ChatHandler                           # test_request_tenant_binding.py:14
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py (3a6110b9f8)
class AgentTalk:
    async def _post_with_agent(self, agent, *, data, attachments, qs, method_name, user_id,
                               user_session, request_session, is_user_bot) -> web.Response  # 2475
        # `agent_name = agent.name` 2491; tenant drop 2493-2494:
        #     if data.pop("tenant", None) is not None:
        #         self.logger.warning("Ignoring client-supplied 'tenant' for agent %s (FEAT-707)", agent_name)
# packages/ai-parrot-server/src/parrot/handlers/chat.py (3a6110b9f8)
class ChatHandler:
    # post: tenant drop 456-459 (variable `chatbot` in scope):
    #     if data.pop('tenant', None) is not None:
    #         self.logger.warning(
    #             "Ignoring client-supplied 'tenant' for chatbot %s (FEAT-707)", getattr(chatbot, 'name', chatbot)
    #         )
# Test harness facts (verified):
#   test_request_tenant_binding.py: recording bot has ask_calls / stream_calls / custom_calls (:51-:53)
#   test_dataset_context_profiles.py:402 test_post_explicit_context_wins — calls talk._post_with_agent(agent, data=..., ...)
#   test_agenttalk_sse_stream.py: _Bot.ask_stream records kwargs in self.calls (:110-:112);
#     _post_handler sets handler.logger = MagicMock() (:200)
```

### Does NOT Exist
- ~~A `persist_turn` strip in any handler today~~ — 0 occurrences of `"persist_turn"` in `handlers/`.
- ~~`data.pop("persist_turn", None) is not None`~~ — NOT the pattern: that is silent for `null` (X8a/X8b). Use key presence.
- ~~An HTTP 400 for the key~~ — rejected by Q5.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/chat.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py", "action": "CREATE"},
    {"path": "wiki/memory/durable-conversation-memory.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Key presence (`"persist_turn" in data`), not value: `false`, `true`, `0` and `null` are all
  dropped **and** logged. This deliberately differs from the neighbouring tenant drop.
- The AgentTalk pop sits in `_post_with_agent`, before both the sync `bot.ask(**data)` and the
  stream `_handle_stream_response(**data)` paths, so one edit covers both (the stream test proves it).
- Server tests assert on the kwargs the handler hands the bot, using the existing harnesses — no new
  harness.

---

## Implementation Blueprint

### Steps (in order)
1. `agent.py` strip — *why*: AC10 (AgentTalk sync + stream).
2. `chat.py` strip — *why*: AC10 (ChatHandler sync, stream, custom method).
3. Tests, then mutations X7a/X7b/X8a/X8b — *why*: AC13.
4. Wiki section — *why*: spec §10, docs policy `required`.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        if data.pop("tenant", None) is not None:' agent.py → 2493)
# AFTER the 2-line tenant drop (2493-2494):
        if "persist_turn" in data:
            data.pop("persist_turn")
            self.logger.warning("Ignoring client-supplied 'persist_turn' for agent %s (FEAT-975)", agent_name)
```

### `packages/ai-parrot-server/src/parrot/handlers/chat.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF "        if data.pop('tenant', None) is not None:" chat.py → 456)
# AFTER the 4-line tenant drop (456-459):
        if 'persist_turn' in data:
            data.pop('persist_turn')
            self.logger.warning(
                "Ignoring client-supplied 'persist_turn' for chatbot %s (FEAT-975)", getattr(chatbot, 'name', chatbot)
            )
```
**Why**: spec M3 skeleton verbatim; same placement as the existing tenant drop.

### `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py` (CREATE)
```python
"""FEAT-975 M3 — a client cannot set persist_turn through AgentTalk or ChatHandler."""
from __future__ import annotations

import pytest

from .test_request_tenant_binding import _chat_handler, _unwrap
from .test_dataset_context_profiles import _pandas_agent, _post_talk
from .test_agenttalk_sse_stream import _post_handler


@pytest.mark.parametrize("path", ["sync", "stream", "custom"])
@pytest.mark.parametrize("value", [False, None], ids=["false", "null"])
async def test_chat_handler_drops_client_persist_turn(path, value):
    # FILL IN: body {"query": "hello", "persist_turn": value} through _chat_handler(...) (custom: method_name=...);
    #          assert "persist_turn" not in bot.ask_calls[-1] / stream_calls[-1] / custom_calls[-1];
    #          assert the warning was logged for BOTH values (key presence) — bounded by AC10
    raise NotImplementedError


@pytest.mark.parametrize("value", [False, None], ids=["false", "null"])
async def test_agenttalk_drops_client_persist_turn(monkeypatch, value):
    # FILL IN: talk = _post_talk(monkeypatch); agent = _pandas_agent();
    #          await talk._post_with_agent(agent, data={"query": "q", "persist_turn": value}, ...) as
    #          test_post_explicit_context_wins (test_dataset_context_profiles.py:402) does;
    #          "persist_turn" not in agent.ask.await_args.kwargs; warning logged — AC10
    raise NotImplementedError


@pytest.mark.parametrize("value", [False, None], ids=["false", "null"])
async def test_agenttalk_stream_drops_client_persist_turn(monkeypatch, value):
    # FILL IN: handler, bot = _post_handler(monkeypatch, {"query": "q", "stream": True, "persist_turn": value},
    #          accept="text/event-stream"); drive the post; "persist_turn" not in bot.calls[-1];
    #          handler.logger.warning called with the FEAT-975 message — AC10
    raise NotImplementedError
```

### `wiki/memory/durable-conversation-memory.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF '## Typed storage errors' durable-conversation-memory.md → 84) -->
<!-- BEFORE it: -->
## Suppressing a turn (persist_turn=False)

<!-- FILL IN: spec §10 first bullet — what it skips (appending the current turn, outbox /
     TurnCompletedEvent, its compaction commit, MessageAddedEvent/Stage2…, agent-memory response
     event); what it does not (history read with its hydration/render side effects, guardrails,
     tools, invoke lifecycle events, usage); independent of use_conversation_history; honoured by
     BaseBot.ask/ask_stream only; never settable from AgentTalk/ChatHandler bodies; a short
     repair-pass example: super().ask_stream(..., use_conversation_history=False, turn_id=turn_id,
     persist_turn=False) -->
```

### FILL IN checklist
- [ ] Three test bodies — bounded by AC10 and the spec §4 server rows.
- [ ] Wiki section text — bounded by spec §10 (first bullet).
- [ ] Mutation proof X7a, X7b, X8a, X8b.

---

## Acceptance Criteria

- [ ] AC10 — AgentTalk (sync, stream) and ChatHandler (sync, stream, custom) never pass a client
      `persist_turn` to the bot and warn on key presence, `null` included.
- [ ] AC11 — `test_request_tenant_binding.py`, `test_dataset_context_profiles.py`,
      `test_agenttalk_sse_stream.py`, `test_agenttalk_stream_failures.py` pass unchanged.
- [ ] AC13 (this task's rows) — X7a, X7b, X8a, X8b each turn their "Required RED" tests RED alone.
- [ ] Wiki section present; `ruff check` clean on the two handler files and the test file.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_request_tenant_binding.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py -q`

---

## Test Specification

See the blueprint block for `test_persist_turn_body_stripped.py` and spec §4 server table rows M3.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agent-persist-turn-flag --feature-id FEAT-975`).
2. Read the spec (§2 HTTP exposure, M3, §10). 3. TASK-6123 must be `done` (the wiki documents its parameter).
4. Re-run the `grep -cF` anchors. 5. Mark `"in-progress"` in `sdd/tasks/index/agent-persist-turn-flag.json`.
6. Implement from the blueprint. 7. Run the Validation Commands and the mutation proof.
8. Commit only the listed files. 9. `parrot sdd task close TASK-6124 agent-persist-turn-flag verified`.
10. Fill the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-05
**Notes**: Key-presence strip + warning in AgentTalk._post_with_agent and ChatHandler.post; 10 tests in test_persist_turn_body_stripped.py; mutations X7a/X7b/X8a/X8b each RED on exactly the required tests; wiki section added. Regression suites (tenant_binding, dataset_context_profiles, sse_stream, stream_failures) green.

**Deviations from spec**: none
