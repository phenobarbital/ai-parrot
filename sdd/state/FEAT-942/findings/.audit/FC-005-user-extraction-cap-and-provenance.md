---
id: FC-005
query_id: Q022
type: read
intent: "User extraction: candidate cap (8?), kinds extracted, where an 'intention' candidate would be added."
executed_at: 2026-12-03T02:04:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-005 — Extraction: one LLM call per response, 8 candidates, provenance capped by verbatim check

## Summary

Source claim CONFIRMED: `MAX_CANDIDATES = 8` per turn, one `client.ask` call with a JSON-array contract.
Two facts the source does not state and that constrain intentions: (1) `explicit` is granted ONLY when the
string value appears verbatim in the user text (`_cap_provenance`); a structured value (dict with trigger
fields) can never be verified and is always `inferred` → `pending`. So "recuérdame revisar el contrato el
viernes" extracted as a structured intention would be born `inferred` under today's rule. (2) The prompt
explicitly tells the model that "a request or instruction for the current task ... is not user knowledge" —
reminders are currently filtered OUT by design. Adding `kind=intention` needs a prompt change, a new
candidate model (the Literal forbids it, `extra="forbid"`), and a provenance rule for structured triggers.
Extraction runs detached in the background after the response, so the agent cannot confirm registration in
the same turn from this path.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  lines: 20-22
  symbol: `MAX_CANDIDATES`
  excerpt: |
    MAX_INPUT_CHARS = 4000
    MAX_OUTPUT_CHARS = 16000
    MAX_CANDIDATES = 8

- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  lines: 28-41
  symbol: `_SYSTEM_PROMPT`
  excerpt: |
    "themselves. Reply with ONLY a JSON array (at most 8 items). Each item has the keys: "
    '"kind" (fact|preference|goal|constraint), "value", "provenance" ...
    "about the user as a person. A request or instruction for the current task (store this, name it "
    "that, do this now) is not user knowledge. Write every value in the language the user used. "

- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  lines: 64-73
  symbol: `_cap_provenance`
  excerpt: |
    value = item.get("value")
    verbatim = isinstance(value, str) and bool(_normalize(value)) and _normalize(value) in _normalize(user_text)
    return {**item, "provenance": "explicit" if verbatim else "inferred"}

- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  lines: 104-154
  symbol: `extract_user_knowledge`
  excerpt: |
    if event.scope.user_id is None:
        return []
    evidence = event.evidence_refs or (f"event:{event.event_id}",)
    response = await client.ask(_delimit(text), model=..., max_tokens=1024, temperature=0.0, ...)
    for item in _parse_items(_response_text(response))[:MAX_CANDIDATES]:

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 105-127
  symbol: `AgentMemoryMixin.complete_memory`
  excerpt: |
    # User extraction is a full provider round trip; it must not delay the answer. The task is
    # owned here and drained by cleanup()/_release_memory_resources().
    task = asyncio.ensure_future(self._record_in_background(manager, event))

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 1038-1091
  symbol: `UnifiedMemoryManager._record_user_knowledge`
  excerpt: |
    candidates = await extract_user_knowledge(event, client=client)
    for index, candidate in enumerate(candidates):
        command = UserKnowledgeCommand(
            event_id=self._candidate_event_id(event.event_id, index),
            candidate=candidate, evidence_refs=event.evidence_refs)
        receipt = await self.user_memory_store.upsert(command, scope=event.scope)

## Notes

`valid_from`/`expires_at` in candidates are converted to UTC from any aware datetime the model emits; there
is no user timezone anywhere to resolve "el viernes" (see FC-014).
