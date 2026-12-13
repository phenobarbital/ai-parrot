---
id: F027
query_id: Q013
type: read
intent: "User-memory recall contract and privacy rules already specified (FEAT-904)."
executed_at: 2026-12-03T02:22:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-012]
---

# F027 — FEAT-904 spec (approved): the whole active profile is delivered on every request; embeddings for user knowledge were rejected; extraction misclassifies

## Summary

`sdd/specs/user-memory-recall-e2e.spec.md` (FEAT-904, approved, 1042 lines; read 15-90 + outline). Contract since FEAT-904: "A user's active, currently valid knowledge reaches the prompt on every request of that user, within the user-knowledge token budget, whatever the question says" — via `UserMemoryStore.profile()` (≤ `max_user_records`=20, lexical ranking). Explicit non-goals: "Embedding-based recall for user knowledge or for the default episodic store … needs an embedding provider, a schema migration and adds latency per request", "New storage backends; the SQLite backend stays the only one wired by `create_memory_manager`". Measured extractor defects motivating the feature: a task instruction stored as a user preference and Spanish statements translated into English values. The codebase contract documents table `user_knowledge` with columns `kind, status, updated_at, valid_from, expires_at, searchable_text, payload`.

## Citations

- path: `sdd/specs/user-memory-recall-e2e.spec.md`
  lines: 57-60
  symbol: `goals`
  excerpt: |
    - A user's active, currently valid knowledge reaches the prompt on **every** request of that user,
      within the user-knowledge token budget, whatever the question says.
    - `user_memory_priority` stops being a setting without effect: `"high"` reserves the user-knowledge
      budget ahead of the other sections, `"normal"` shares the budget by weight.

- path: `sdd/specs/user-memory-recall-e2e.spec.md`
  lines: 72-82
  symbol: `non-goals`
  excerpt: |
    - Embedding-based recall for user knowledge or for the default episodic store. Rejected for this
      feature: it needs an embedding provider, a schema migration and adds latency per request.
    - Changing `recall_scopes` / `visible_to_scope` visibility, the citation and review admission rules of FEAT-903, or the dynamics model.
    - New storage backends; the SQLite backend stays the only one wired by `create_memory_manager`.

- path: `sdd/specs/user-memory-recall-e2e.spec.md`
  lines: 51-53
  symbol: `extractor-defects`
  excerpt: |
    Secondary observations from the same run: the extractor stored a task instruction as a user
    preference (`"Use the key 'temas_pendientes' for the list of pending topics"`), and it translated
    Spanish statements into English values.

- path: `sdd/specs/user-memory-recall-e2e.spec.md`
  lines: 695-696
  symbol: `user_knowledge-table`
  excerpt: |
    # table user_knowledge: columns kind, status, updated_at, valid_from, expires_at, searchable_text, payload (lines 29-44)
    # searchable_text = f"{normalized_key or ''} {json.dumps(value, ensure_ascii=False)}"

- path: `sdd/specs/user-memory-recall-e2e.spec.md`
  lines: 33-36
  symbol: `measured-run`
  excerpt: |
    ... After the agent closes, the SQLite store holds 4–5 `active` / `explicit` records
    (for example `response_length_preference = "Prefers short answers, one or two sentences at most"`) and one episode per turn.

## Notes

- Value question for the Schema Ledger: with ≤20 active atoms already injected on every request, a `basic` schema that restates ≥3 of those atoms adds tokens, not information, unless it (a) replaces its member atoms in the packed block, or (b) captures something atoms cannot — recurrence across sessions/time ("los lunes") that no single atom states. The source's example needs temporal co-occurrence evidence that `UserKnowledge` atoms do not carry (session is evidence, not identity; no weekday).
- The source's `prepare_memory` retrieval "por `domain`/BM25/coseno" contradicts the shipped design: no BM25/FTS index and no vectors on `user_knowledge` (lexical `query_terms` ranking over `searchable_text`); the brain uses FTS, the user store does not.
- Observed volume: 4–5 active records after a two-statement session. The source's admission floor (k=3 atoms, s=2 sessions, d=7 days) will leave most users below the gate for a long time — stage-1 cut is the common case, which is the design intent but also means schemas are rare.
- Extractor reliability (task instruction → preference) matters more for intentions: "recuérdame X el viernes" is exactly the kind of task-local request the FEAT-904 prompt now EXCLUDES ("The prompt excludes task-local requests and instructions", wiki/memory/user-memory.md line 189). Intention capture must be a deliberate, separate candidate class or an explicit tool call, not a side effect of loosening that exclusion.
- Live proof pattern to reuse for acceptance: `examples/memory/agent_memory_e2e.py` + `packages/ai-parrot/tests/e2e/test_agent_memory_live.py` (opt-in `PARROT_TEST_REAL_LLM=1`).
