---
id: FC-003
query_id: Q011
type: read
intent: "Read the tool loop of BedrockConverseBase.ask(): loop condition, any round limit, how tool errors are returned, the FEAT-550 tools-disabled final attempt."
executed_at: 2026-12-11T19:54:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-003 — `BedrockConverseBase.ask()` loops on `while True` with no round limit

## Summary

`ask()` runs its tool loop as `while True:` and leaves it only when `stopReason != "tool_use"` or when the FEAT-550 token budget is exhausted. There is no round counter used as a limit (`_lc_round_number` is telemetry only) and no `max_iterations`-style parameter. A tool exception is converted to a `toolResult` with `status: "error"` and `str(e)` as text and the loop continues, so a model that keeps repeating a failing call is never stopped by the client. The only tools-disabled final turn is `_finalize_budgeted`, reached solely through `BudgetExhausted`.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1424-1439
  symbol: `BedrockConverseBase.ask`
  excerpt: |
    while True:
        # FEAT-404: time this round's SDK call (including a fallback
        # retry, if any) for the round event's duration_ms.
        _lc_round_t0 = time.perf_counter()
        _budget_round_number = _lc_round_number + 1
        _budget_exhausted: Optional[BudgetExhausted] = None
        try:
            async with self._budgeted_attempt(

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1495-1517
  symbol: `BedrockConverseBase.ask` (budget-forced final attempt)
  excerpt: |
    if _budget_exhausted is not None:
        # Ordinary work is denied: the owner attempts ONE tools-disabled
        # final attempt; a child scope re-raises to its owner (spec §2.3).
        result = await self._finalize_budgeted(
            payload,
            bedrock_messages=bedrock_messages,
            ...
        _budget_forced = True
        ...
        break

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1552-1579
  symbol: `BedrockConverseBase.ask` (tool dispatch)
  excerpt: |
    if result.get("stopReason") == "tool_use":
        ...
            try:
                start_time = time.time()
                tool_result = await self._execute_tool(tool_name, tool_input)
                ...
                        "toolResult": {
                            "toolUseId": tool_id,
                            "content": [{"text": str(tool_result)}],

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1580-1616
  symbol: `BedrockConverseBase.ask` (tool exception → toolResult)
  excerpt: |
    except Exception as e:
        ...
        if isinstance(e, HitlAuditUnavailable):
            raise
        if isinstance(e, HumanInteractionInterrupt):
            ...
            raise
        elif isinstance(e, BudgetError):
            raise
        tc.error = str(e)
        tool_result_blocks.append({"toolResult": {"toolUseId": tool_id, "content": [{"text": str(e)}], "status": "error"}})

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1635-1643
  symbol: `BedrockConverseBase.ask` (loop continuation / exit)
  excerpt: |
    bedrock_messages.append({"role": "assistant", "content": content_blocks})
    bedrock_messages.append({"role": "user", "content": tool_result_blocks})
    payload["messages"] = bedrock_messages
    else:
        bedrock_messages.append({"role": "assistant", "content": content_blocks})
        break

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 564-667
  symbol: `BedrockConverseBase._finalize_budgeted`
  excerpt: |
    (outline doc) Owner-only, one tools-disabled final attempt inside A_final (spec §2.3); raises BudgetExhausted with partial_text otherwise.

## Notes

- `ask()`'s signature has no round-limit keyword (signature not fully read; grep for `max_iterations|max_tool_rounds|_MAX_` over the file returns only `_max_tool_rounds = 25` at line 1850, inside `ask_stream`).
- Tools are dispatched sequentially (a plain `for block in content_blocks`), each through `self._execute_tool` (FC-009) — so a guard placed in `AbstractClient._execute_tool` covers this loop.
- `_finalize_budgeted`'s body (564-667) was not read; only its outline docstring. How it disables tools (drops `toolConfig`?) needs a read before it is reused for a round-limit final turn.
- `NovaClient` inherits this method unchanged (FC-010).
