# TASK-7047: Knowledge ask stream marks a mid-stream refusal

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b9eeeba54176`

---

## Context

Ledger `issue:b9eeeba54176` lists seven suggestions from the independent FEAT-1089 review. This
task implements item (5) and deliberately leaves the other six out (see "NOT in scope"; each needs
a refactor across several handlers or an owner decision).

Item (5): `AgentKnowledgeHandler._ask_stream`
(`packages/ai-parrot-server/src/parrot/handlers/knowledge.py:173`) streams the answer as chunked
plain text with status 200. When a tool call is refused mid-stream, the loop sees
`protected_turn_denied()` and just breaks (line 197-198): the client receives a 200 body that ends
after partial text, with nothing that says the turn was refused. The same method already has a
marker convention for failures: on an exception it writes `b"\n[error] Internal server error"`
(line 205).

Implements spec §3 Module 18.

---

## Scope

**Ladder**: R6 · reuses the `[error]` marker convention of the same method (verified: `packages/ai-parrot-server/src/parrot/handlers/knowledge.py:205`) · est. 2 LOC

- In `_ask_stream`, write `b"\n[error] Access denied"` to the response before leaving the loop on
  `protected_turn_denied()`.
- Update `test_knowledge_stops_after_swallowed_tool_denial` to expect the marker as the last chunk.

**NOT in scope** (items of `issue:b9eeeba54176` this task leaves out; record them in the Completion Note):
- (1) `ToolGate`, `chat.py` `authorize_tool` and `stream.py` `_check_tool` duplicate the per-dispatch check; `stream.py` lacks the 503 mapping — refactor across three handlers.
- (2) The same-principal re-check copied across data/chat/agent/a2ui/infographic/knowledge — refactor across six handlers.
- (3) `AgentTalk._handle_hitl_resume_inner` derives the respondent with `resolve_user_id(None, request_session)` — replacing it removes the session-derived check that `test_unauthenticated_rejected` pins; needs an owner decision.
- (4) Synchronous infographic render attribution.
- (6) Resuming a turn suspended under superuser impersonation.
- (7) Owner or tenant binding of registered analysts.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/knowledge.py` | MODIFY | Write the refusal marker before `break` |
| `packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py` | MODIFY | Expect the marker after a refused tool |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.manager import protected_dispatch, protected_turn_denied  # verified: packages/ai-parrot-server/src/parrot/handlers/knowledge.py:41
from parrot.handlers.navigator_access import ToolGate, authorize_protected_action  # verified: packages/ai-parrot-server/src/parrot/handlers/knowledge.py:40
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/knowledge.py
class AgentKnowledgeHandler(BaseView):  # line 54
    async def _ask_stream(self, agent: AbstractBot) -> web.StreamResponse:  # line 173
        # lines 196-202:
        #         async for chunk in stream:
        #             if protected_turn_denied():
        #                 break
        #             if not chunk or isinstance(chunk, AIMessage):
        #                 continue
        #             await response.write(str(chunk).encode("utf-8"))
        #             await response.drain()
        # lines 203-207:
        # except Exception as exc:  # pragma: no cover - defensive
        #     self.logger.exception("Error during ask_stream: %s", exc)
        #     await response.write(b"\n[error] Internal server error")
        # finally:
        #     await response.write_eof()

# packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py
class _FakeStreamResponse:  # line 140 — records `chunks: list[bytes]` and `eof`
async def test_knowledge_stops_after_swallowed_tool_denial(monkeypatch: pytest.MonkeyPatch) -> None:  # line 308
    # line 334: assert response.chunks == [b"before"]
```

### Does NOT Exist
- ~~An SSE `error` event in `knowledge.py`~~ — the route streams `text/plain`; the marker is a text line
- ~~`AgentKnowledgeHandler._write_error()`~~ — no helper; write the bytes inline as line 205 does
- ~~`response.set_status()` after `prepare`~~ — the 200 status is already sent; it cannot change

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/knowledge.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/knowledge.py#AgentKnowledgeHandler._ask_stream",
    "sym:packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py#test_knowledge_stops_after_swallowed_tool_denial"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The marker text is fixed: `b"\n[error] Access denied"`. It names no tool and no policy.
- No agent text is written after the refusal: the marker is the only write, then `break`.
- `write_eof()` stays in the `finally` block.

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/knowledge.py:205` — the existing `[error]` line

---

## Implementation Blueprint

### Steps (in order)
1. Add the marker write in `_ask_stream` — *why*: a 200 body cut short is otherwise indistinguishable from a complete answer.
2. Update the existing test — *why*: it asserts the exact chunk list.
3. Run the Validation Command and `ruff check` on both files.

### `packages/ai-parrot-server/src/parrot/handlers/knowledge.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '                    if protected_turn_denied():' packages/ai-parrot-server/src/parrot/handlers/knowledge.py)
# AFTER — insert below `                    if protected_turn_denied():` (verified: knowledge.py:197), above its `break`:
                        await response.write(b"\n[error] Access denied")
```
**Why**: same convention as the exception branch, so existing clients that look for `[error]`
already handle it.

### `packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '    assert response.chunks == [b"before"]' packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py)
# REPLACE that line (test_knowledge_handler.py:334) with:
    assert response.chunks == [b"before", b"\n[error] Access denied"]
```
Also change the test docstring to
`"""Stream cleanup runs inside the protected turn; a refusal ends the body with an error marker and no further text."""`.

**Why**: `b"withheld"` must still be absent; the marker is the only addition.

### FILL IN checklist
- [ ] none — both edits are fully specified

---

## Acceptance Criteria

Covers: AC25

- [ ] After a refused tool call, the streamed body ends with `\n[error] Access denied` and contains no agent text produced after the refusal
- [ ] `ruff check` is clean on both files
- [ ] The Completion Note lists items (1), (2), (3), (4), (6) and (7) of `issue:b9eeeba54176` as not implemented

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py -q`

---

## Test Specification

`test_knowledge_stops_after_swallowed_tool_denial` with the new expected chunk list. All other
tests of the file stay unchanged and must pass.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks exactly
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7047 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered. List the items of
`issue:b9eeeba54176` left out: (1), (2), (3), (4), (6), (7).

**Deviations from spec**: none | describe if any
