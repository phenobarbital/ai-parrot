---
id: F017
query_id: Q031
type: grep
intent: "Find handler tests covering session datasets binding/streaming for AC1 reuse."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-022]
parent_id: null
depth: 0
---

# F017 — Server tests touching session-dataset binding / session clones

## Summary

5 matches, all for `create_session_clone`; `_bind_session_datasets` is not referenced by name in `packages/ai-parrot-server/tests/`. Files: `tests/manager/test_scoped_bot_lifecycle.py` (439, 494 - clones built from a scoped agent with a session manager), `tests/handlers/test_dataset_context_profiles.py` (621, 820 - clones with context managers) and `tests/handlers/test_agent_uploads.py` (379 - a mocked tool whose `create_session_clone` returns a mock session tool).

## Citations

- path: `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`
  lines: 439
  symbol: `scoped bot lifecycle test`
  excerpt: |
                tool = agent._get_python_pandas_tool().create_session_clone(dataset_manager=session)

- path: `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`
  lines: 494
  symbol: `scoped bot lifecycle test`
  excerpt: |
        tool = agent._get_python_pandas_tool().create_session_clone(dataset_manager=session)

- path: `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py`
  lines: 621
  symbol: `dataset context profile test`
  excerpt: |
        clone = source.create_session_clone(dataset_manager=await _context_manager(agent))

- path: `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py`
  lines: 820
  symbol: `dataset context profile test`
  excerpt: |
        clone = shared.create_session_clone(dataset_manager=session_dm)

- path: `packages/ai-parrot-server/tests/handlers/test_agent_uploads.py`
  lines: 379
  symbol: `upload handler test (mock clone)`
  excerpt: |
        original_tool.create_session_clone.return_value = session_tool

## Notes

- No handler test found by this grep drives `post()` through streaming or cancellation while asserting REPL resources, so AC1's 'pruebas del handler con streaming y cancelacion' starts from these three files as fixtures, not from an existing lifecycle test.
- `test_agent_uploads.py` reaches the clone path with mocks: an awaited close on the clone must be mock-tolerant or these tests need an AsyncMock.
