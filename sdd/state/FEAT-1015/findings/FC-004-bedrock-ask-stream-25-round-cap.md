---
id: FC-004
query_id: Q012
type: read
intent: "Read the tool loop of BedrockConverseBase.ask_stream(): the 25-round safety cap and what happens when it is reached."
executed_at: 2026-12-11T19:55:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-004 — `ask_stream()` caps at 25 rounds and then just exits: no tools-disabled final turn

## Summary

`ask_stream()` loops `for _round in range(_max_tool_rounds)` with a hardcoded local `_max_tool_rounds = 25`; the comment says "same depth as ask()", but `ask()` has no cap at all (FC-003). When the 25th round still ends in `tool_use`, the tools are executed, `stop_reason` is reset to `None`, the `for` ends, and the method yields a terminal `AIMessage` built from whatever text was streamed — no forced synthesis turn, no warning, `stopReason: None`. Tool exceptions become `status: "error"` toolResults exactly as in `ask()`.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1846-1856
  symbol: `BedrockConverseBase.ask_stream`
  excerpt: |
    all_tool_calls: List[ToolCall] = []
    accumulated_text = ""
    stop_reason: Optional[str] = None
    usage_dict: Dict[str, Any] = {}
    _max_tool_rounds = 25  # safety cap, same depth as ask()
    ...
    for _round in range(_max_tool_rounds):

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1976-1991
  symbol: `BedrockConverseBase.ask_stream` (tool dispatch)
  excerpt: |
    if stop_reason == "tool_use" and _tool_use_blocks:
        tool_result_blocks: List[Dict[str, Any]] = []
        for tb in _tool_use_blocks:
            ...
            try:
                start_time = time.time()
                tool_result = await self._execute_tool(tb["name"], tool_input)

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 2030-2056
  symbol: `BedrockConverseBase.ask_stream` (error result, loop tail, post-loop)
  excerpt: |
    tc.error = str(e)
    tool_result_blocks.append({"toolResult": {"toolUseId": tb["toolUseId"], "content": [{"text": str(e)}], "status": "error"}})
    ...
    bedrock_messages.append({"role": "user", "content": tool_result_blocks})
    payload["messages"] = bedrock_messages
    # Reset for next round — stop_reason will be overwritten.
    stop_reason = None
    else:
        # No tool call (or tools disabled) — done.
        break
    synthetic_response = {"output": {"message": {"role": "assistant", "content": [{"text": accumulated_text}]}}, "stopReason": stop_reason, ...}

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1919-1954
  symbol: `BedrockConverseBase.ask_stream` (budget-forced streamed final attempt)
  excerpt: |
    except BudgetExhausted:
        # Ordinary work denied: the owner attempts ONE tools-disabled
        # final attempt, streaming its text in-band (spec §2.3/§2.4).
        final_stream, _hf = await self._finalize_budgeted(
            payload,
            ...
            stream=True,
        )

## Notes

- At cap exhaustion with no text emitted in any round, the caller receives an `AIMessage` whose text is empty.
- The streamed tools-disabled final turn already exists for the budget path (`_finalize_budgeted(..., stream=True)` returns `(final_stream, handle)`), which is the natural template for a round-limit final turn.
- `ask_stream()` passes no `trace_context` to `_apply_cache_hints` (line 1801-1804), unlike `ask()`.
