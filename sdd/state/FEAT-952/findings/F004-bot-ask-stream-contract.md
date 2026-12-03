---
id: F004
query_id: Q019
type: grep
intent: "Locate and read the bot-level ask_stream contract (what it yields: text chunks, final AIMessage, events). Covers Q020."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-007]
---

# F004 — bot.ask_stream yields str chunks then exactly one final AIMessage

## Summary

`AbstractBot.ask_stream` (abstract.py) and the concrete `ask_stream` in bots/base.py are both typed `AsyncIterator[Union[str, AIMessage]]`: successive string chunks, then the final element is an `AIMessage` carrying full text + metadata, "yielded exactly once (spec §2.4)". The iterator yields NO tool/lifecycle/thinking events — those are emitted out of band on the event registry (`self.events.emit`), which is why stream.py subscribes to the global registry. Eight `ask_stream` definitions exist (bots: abstract, base, voice, database/agent, mixins/glossary; cli/loaders; clients: base, openai_base).

## Citations

- path: `packages/ai-parrot/src/parrot/bots/abstract.py`
  lines: 5748-5775
  symbol: `AbstractBot.ask_stream`
  excerpt: |
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream responses using the same preparation logic as :meth:`ask`.

        Yields successive string chunks of the response. The final yielded
        element is an :class:`~parrot.models.responses.AIMessage` containing
        the full response text together with response metadata (token usage,
        model information, etc.).
        """

- path: `packages/ai-parrot/src/parrot/bots/base.py`
  lines: 2252-2283
  symbol: `ask_stream`
  excerpt: |
    async def ask_stream(
        self,
        question: str,
        session_id: Optional[str] = None,
        ...
        tenant: Optional[str] = None,
        **kwargs,
    ) -> AsyncIterator[Union[str, AIMessage]]:

- path: `packages/ai-parrot/src/parrot/bots/base.py`
  lines: 2650-2670
  symbol: `ask_stream`
  excerpt: |
    yield transformed_chunk
    ...
    # AIMessage yielded exactly once (spec §2.4) — do NOT also yield its text
    ...
    yield _stream_tail

- path: `packages/ai-parrot/src/parrot/bots/base.py`
  lines: 2775-2798
  symbol: `ask_stream`
  excerpt: |
    await self.events.emit(
    ...
    yield ai_message

## Notes

**From FC-007:**
base.py body was sampled by line-filter (yield/emit lines), not read in full; the enclosing class name at L2252 was not confirmed. Also seen: L2319-2320 direct-skill reply short-circuit (yields reply + built response) and L2345 `bind_tool_event_capture`. Any SSE layer over AgentTalk therefore needs no change to the bot contract for text + final message; tool events require the registry subscription pattern of FC-004.
