---
id: FC-005
query_id: Q019
type: grep
intent: "Round caps and loop conditions across the Bedrock client (resume() included)."
executed_at: 2026-12-11T19:56:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-005 — Three tool loops in `bedrock.py`: `ask` and `resume` unbounded, `ask_stream` capped at 25

## Summary

A grep for loop conditions and cap names over `bedrock.py` finds exactly three tool loops: `while True` at line 1424 (`ask`), `for _round in range(_max_tool_rounds)` at 1856 (`ask_stream`, cap 25 defined at 1850) and `while True` at 2186 (`resume`). `resume()` repeats the `ask()` loop body (budget final attempt on `BudgetExhausted`, tool exception → error toolResult) with no round limit. No module-level cap constant and no `max_iterations` name exists in the file.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1424
  symbol: `BedrockConverseBase.ask`
  excerpt: |
    while True:

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1850-1856
  symbol: `BedrockConverseBase.ask_stream`
  excerpt: |
    _max_tool_rounds = 25  # safety cap, same depth as ask()
    ...
    for _round in range(_max_tool_rounds):

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 2186-2226
  symbol: `BedrockConverseBase.resume`
  excerpt: |
    while True:
        ...
        except BudgetExhausted:
            result = await self._finalize_budgeted(
                payload,
                bedrock_messages=bedrock_messages,
                ...
            _budget_forced = True
            ...
            break

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 2270-2330
  symbol: `BedrockConverseBase.resume` (tool dispatch and exception handling)
  excerpt: |
    if result.get("stopReason") == "tool_use":
        ...
            try:
                start_time = time.time()
                tool_result = await self._execute_tool(tool_name, tool_input)
            ...
            except Exception as e:
                ...
                tc.error = str(e)
                tool_result_blocks.append(

## Notes

- `invoke()` (2399-2549) was not read; the grep shows no loop inside it.
- `resume()`'s payload (2152-2159) carries `toolConfig` but no `system` block and no cache hints.
