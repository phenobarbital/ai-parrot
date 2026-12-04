# HOTFIX-stream-routes-identity-2: CLI server proxy understands the SSE error frame

**Feature**: Brief stream-routes-identity
**Spec**: `sdd/briefs/stream-routes-identity.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S
**Depends-on**: HOTFIX-stream-routes-identity-1
**Assigned-to**: unassigned

---

## Context

Read the brief first: its Root cause, Decisions and Assumptions are binding.

---

## Scope

- In `_ServerBotProxy.ask_stream`, a frame with `type == "error"` raises `AgentLoadError` with `data.message`.
- Keep the legacy `error:` line handling (older servers).
- Update the `_iter_sse` docstring/comment to describe both. Add a test for the new frame; keep the legacy test.

**NOT in scope**: server code, session handling in the REPL.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/cli/loaders.py` | MODIFY | Handle error frame; keep legacy line |
| `packages/ai-parrot/tests/cli/test_loaders_server.py` | MODIFY | Cover both error shapes |

---

## Codebase Contract (Anti-Hallucination)

### Existing Signatures to Use
- `packages/ai-parrot/src/parrot/cli/loaders.py`: `_iter_sse` :62 (legacy `error:` branch :85); frame dispatch in `ask_stream`, `ai_message` branch :348.
- `AgentLoadError(name, message=...)`, already used in the same method.
- `packages/ai-parrot/tests/cli/test_loaders_server.py`: `_make_error_app` and `test_error_line_raises` cover the legacy line.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/cli/loaders.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/cli/test_loaders_server.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/cli/loaders.py#_iter_sse"
  ]
}
```

---

## Implementation Notes

- Frame shape: `{"type":"error","data":{"message","session_id","turn_id"}}` followed by `[DONE]`.

---

## Acceptance Criteria

- [ ] New error frame raises `AgentLoadError` carrying the server message.
- [ ] Legacy `error:` line still raises.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/cli/test_loaders_server.py -q`

---

## Completion Note

Implemented by seat `gpt-5.6-terra` (codex, attempt 1, 291 s, token usage not reported) and merged with no review
corrections. `test_loaders_server.py`: 8 passed. Merge tier green; its 5 reds in `test_e2e_workspace.py` and
`test_integration.py` were classified as baseline reds by the gate. Review recorded via `coder_record_review`.
