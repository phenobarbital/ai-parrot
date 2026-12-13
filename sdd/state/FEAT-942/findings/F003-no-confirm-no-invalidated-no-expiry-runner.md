---
id: F003
query_id: Q049
type: grep
intent: "Find how provenance explicit/inferred and pending/active confirmation are represented."
executed_at: 2026-12-03T02:02:00Z
duration_ms: 0
parent_id: FC-001
depth: 1
lane_ids: [FC-003]
---

# F003 — There is no confirm operation, no writer of `invalidated`, and no expiry runner

## Summary

Source claim FALSE in practice: "solo lo explicit o confirmado pasa a active" is a model invariant, but NO
code path confirms a pending record. `UserKnowledgeCommand.operation` is upsert|correct|forget; nothing in
`memory/` sets `confirmed_at` except `_make_knowledge` for explicit candidates. An inferred fact stays
`pending` forever unless an explicit `correct` supersedes it. Pending records are never served
(`_ACTIVE_VALID_SELECT` requires `status = 'active'`) and no tool lists them to the user: `AgentMemoryToolkit`
exposes status/recall/cite/review/forget/sync/import_feedback only. Likewise `invalidated` is declared in
the Literal but written nowhere, and `expires_at` is only a read-time filter — no job expires, demotes or
deletes user records. The proposal's "confirmation flow" and "expiry → demotion" therefore have no existing
mechanism to extend; both must be built, and a confirm op would also benefit plain `UserKnowledge`.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 1143-1177
  symbol: `UserMemoryStore._make_knowledge`
  excerpt: |
    status = candidate.initial_status
    ...
    confirmed_at=now if candidate.provenance == "explicit" else None,
    valid_from=candidate.valid_from or now,
    expires_at=candidate.expires_at,

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 509-578
  symbol: `UserMemoryStore.correct`
  excerpt: |
    elif current.status not in ("active", "pending") or current.revision != command.expected_revision:
        receipt = UserMemoryReceipt(..., status="conflict")
    elif not self._same_claim_context(current, command):

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 1179-1189
  symbol: `UserMemoryStore._same_claim_context`
  excerpt: |
    return bool(
        candidate is not None
        and candidate.provenance == "explicit"
        and candidate.kind == current.kind
        and candidate.normalized_key == current.normalized_key
        and candidate.context == current.context
    )

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 1217-1228
  symbol: `UserMemoryStore._supersede`
  excerpt: |
    superseded = current.model_copy(update={"status": "superseded", "updated_at": now})
    "UPDATE user_knowledge SET status = 'superseded', updated_at = ?, payload = ? WHERE knowledge_id = ?"

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/toolkit.py`
  lines: 79-226
  symbol: `AgentMemoryToolkit`
  excerpt: |
    async def memory_status(self) -> dict[str, Any]:
    async def memory_recall(self, query: str, limit: int = 5) -> ...
    async def memory_cite(self, memory_ids: list[str], exposure_id: str) -> ...
    async def memory_review(
    async def memory_forget(self, command: dict[str, Any]) -> dict[str, Any]:
    async def memory_sync(self) -> dict[str, Any]:
    async def memory_import_feedback(self) -> dict[str, int]:

## Notes

Grep `confirm|"pending"` over `memory/user`, `memory/unified`, `memory/agent_memory`: 11 hits, all in
`user/models.py`, `user/store.py` (status guards) and one docstring in `user/extraction.py`. Grep
`invalidated` over `memory/`: only `user/models.py:86`. Absence claims — worth a probe (`absent` checks).
[cross-lane: type=wiki_query, intent=Was a confirm/pending-review flow specified but deferred in user-memory-recall-e2e or agent-memory-mixin specs?]
