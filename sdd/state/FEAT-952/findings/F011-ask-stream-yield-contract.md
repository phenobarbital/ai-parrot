---
id: F011
query_id: Q005
type: wiki_query
intent: "Find prior SDD work on ask_stream homologation and streaming event contracts (FEAT-181 and later)."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FW-005]
---

# F011 — ask_stream yields N-1 str chunks then one final AIMessage (homologation spec)

## Summary

`sdd/specs/homologate-llm-clients-askstream.spec.md` (its body declares **Feature ID FEAT-174**; the research state lives under `sdd/state/FEAT-181/`) fixes the stream contract every transport relies on: `ask_stream` yields `Union[str, AIMessage]` — text chunks followed by exactly one final `AIMessage`. Handlers were declared unchanged because they already branch on `isinstance(chunk, AIMessage)`. Streaming tool-call support was an explicit non-goal, so the iterator itself carries no tool events; tool activity is only observable through the lifecycle event registry (see FW-003).

## Citations

- path: `sdd/specs/homologate-llm-clients-askstream.spec.md`
  lines: 41-55
  symbol: `Goals / Non-Goals`
  excerpt: |
    - **G1**: Every LLM client's `ask_stream` yields `Union[str, AIMessage]` — N-1
      `str` chunks followed by 1 final `AIMessage` with best-effort metadata.
    - Modifying consumers/handlers — they already support `Union[str, AIMessage]`.
    - Adding streaming tool-call support (separate feature).

- path: `sdd/specs/homologate-llm-clients-askstream.spec.md`
  lines: 101-106
  symbol: `Integration table`
  excerpt: |
    | `AbstractClient.ask_stream` | modifies return type | `AsyncIterator[str]` → `AsyncIterator[Union[str, AIMessage]]` |
    | `StreamHandler` | unchanged | Already checks `isinstance(chunk, AIMessage)` ...
    | `AgentHandler` | unchanged | Already checks `isinstance(chunk, AIMessage)` at line 2007 |

## Notes

**From FW-005:**
Line numbers are positions inside the wiki page render of the spec (page header adds a few lines) — approximate, re-verify before quoting. The spec's own line references into handlers (72/119/175/324, 2007) are stale. Wiki ids: `file:sdd/tasks/index/homologate-llm-clients-askstream.json` (1.00), `sym:packages/ai-parrot/tests/clients/test_bedrock_integration.py#TestBedrockIntegration.test_streaming_chunk_validation` (1.00, "yields well-formed str chunks followed by a single ..."). FEAT-ID mismatch (spec says FEAT-174, state dir FEAT-181) is pre-existing, not investigated.
[cross-lane: type=grep, intent=locate the bot-level ask_stream (AbstractBot/BaseBot) and confirm it yields str chunks then the final AIMessage]
