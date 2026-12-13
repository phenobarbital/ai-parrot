---
id: F013
query_id: Q007
type: wiki_related
intent: "Discover modules that reference the AgentTalk handler module (routes, UI, tests)."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FW-007]
---

# F013 — Neighbours of handlers/agent.py: auth/retry-safety deps and the tests pinned to it

## Summary

`wikitoolkit related file:packages/ai-parrot-server/src/parrot/handlers/agent.py` shows outgoing references to the auth stack (`parrot/auth/pending.py`, `retry_safety.py`, `oauth2/models.py`, `session_identity.py`, `credentials.py`, `eval_context.py`) and incoming references from one source module (`handlers/a2ui.py`) plus ~17 test modules. Tests that pin the stream wire contract: `tests/unit/test_agenttalk_auth_required_stream.py`, `tests/handlers/test_suggestions_trailer.py`, `tests/handlers/test_agent_a2ui_stream.py` (asserts the `X-Parrot-Stream: chunked-aimessage` header literal and `separator = b"\n\x00"` are unchanged). The related edges do not show where the AgentTalk route is registered.

## Citations

- path: `packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py`
  symbol: `TestA2UIStreamContract.test_chunked_wire_contract_unchanged`
  excerpt: |
    # Header value and separator bytes are the public contract — must not change.
    assert _has(r"{q}X-Parrot-Stream{q}:\s*{q}chunked-aimessage{q}")
    assert _has(r"separator = b{q}\\n\\x00{q}")

- path: `packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py`
  lines: 85-105
  symbol: `test_agenttalk_retry_safety`
  excerpt: |
    Only one pre-dispatch requirement is retry-safe; bodies and multiple requirements are not.

- path: `packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py`
  symbol: `module`
  excerpt: |
    FEAT-752 rev 0.3 TASK-4807 — opt-in trailing suggestions frame on the AgentTalk stream.

- path: `packages/ai-parrot-server/src/parrot/handlers/a2ui.py`
  symbol: `module`
  excerpt: |
    ← (references) handlers/agent.py

## Notes

**From FW-007:**
Other referencing tests (not stream-specific): `test_paused_envelope.py`, `test_hitl_web_suspend_resume.py`, `test_agenttalk_resume_unit.py`, `test_agenttalk_dual_emit.py`, `test_agenttalk_dataset_router.py`, `handlers/test_agent_voice*.py`, `handlers/test_a2ui_handler.py` (`{agent_id}/a2ui` must not shadow `chat/{agent_id}`).
[cross-lane: type=grep, intent=find where the AgentTalk route chat/{agent_id} is registered (BotManager setup)]
