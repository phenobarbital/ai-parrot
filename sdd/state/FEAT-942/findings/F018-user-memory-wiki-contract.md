---
id: F018
query_id: Q002
type: read
intent: "Documented contract of user memory: model fields, statuses, extraction limits, evidence validation, physical erasure."
executed_at: 2026-12-03T02:02:00Z
duration_ms: 0
parent_id: FW-001
depth: 1
lane_ids: [FW-002]
---

# F018 — wiki/memory/user-memory.md: the fields the source claims exist do exist; identity is (tenant, agent, user); forget is physical erasure

## Summary

The techwiki page confirms every `UserKnowledge` field the source relies on: `kind ∈ {fact, preference, goal, constraint}`, `provenance ∈ {explicit, inferred}`, `status ∈ {active, pending, superseded, invalidated}`, `evidence_refs`, `confirmed_at`, `valid_from`/`expires_at`, `revision`, `supersedes_id`; receipt statuses `applied/duplicate/conflict/ignored/storage_unavailable`. Two corrections to the source: (1) scope is `(tenant_id, agent_id, user_id)`, not `(tenant_id, user_id)`; (2) `forget` physically deletes the whole claim chain with `secure_delete` and leaves only hashed suppression markers — a schema citing a forgotten atom would hold a dangling id unless the cascade runs in the same transaction. Extraction is one tool-free LLM call, ≤4,000 chars in, ≤8 validated candidates out, and the `explicit`/`inferred` label is chosen by the model ("not verified user authority").

## Citations

- path: `wiki/memory/user-memory.md`
  lines: 50-67
  symbol: `UserKnowledge`
  excerpt: |
    | `kind` | `Literal["fact", "preference", "goal", "constraint"]` | Knowledge type |
    | `provenance` | `Literal["explicit", "inferred"]` | ...
    | `status` | `Literal["active", "pending", "superseded", "invalidated"]` | Current status |
    | `confirmed_at` | `datetime | None` | Confirmation timestamp |
    | `valid_from` / `expires_at` | `datetime | None` | Validity window |
    | `revision` | `int` | Revision number (compare-and-swap) |
    | `supersedes_id` | `str | None` | ID of the superseded knowledge |

- path: `wiki/memory/user-memory.md`
  lines: 85-94
  symbol: `UserKnowledgeCommand`
  excerpt: |
    | `operation` | `Literal["upsert", "correct", "forget"]` | Defaults to `upsert` |
    `UserMemoryReceipt` reports `knowledge_id`, `revision` and a `status` of `applied`, `duplicate`, `conflict`, `ignored` or `storage_unavailable`.

- path: `wiki/memory/user-memory.md`
  lines: 186-191
  symbol: `extract_user_knowledge`
  excerpt: |
    ... bounds input to 4,000 characters, and makes one tool-free extraction call with `temperature=0`.
    It accepts at most eight validated candidates from a bounded JSON response. ...
    Model provenance and candidate selection remain model output, not deterministic extraction behavior or verified user authority.

- path: `wiki/memory/user-memory.md`
  lines: 238-250
  symbol: `scope-and-status`
  excerpt: |
    - User knowledge is scoped by `(tenant_id, agent_id, user_id)`
    - An `explicit` candidate is admitted `active`; an `inferred` one is admitted `pending`, and `recall` returns only active, currently valid facts

- path: `wiki/memory/user-memory.md`
  lines: 256-267
  symbol: `evidence-and-erasure`
  excerpt: |
    - `chatstorage/...` evidence references fail closed: a command carrying one is `ignored` unless the store was built with an `evidence_tenant_resolver` ...
    - `forget` runs in one transaction: it deletes the whole claim chain (superseded revisions included) and its event rows, with `PRAGMA secure_delete=ON`, and writes a suppression marker that holds only hashes (no content)
    - `user_derivative_forgets` records the source episodes for derivative invalidation; nothing in this feature reads it yet (FEAT-889 consumes it)

- path: `wiki/memory/user-memory.md`
  lines: 105-120
  symbol: `profile-delivery`
  excerpt: |
    `UnifiedMemoryManager.prepare_context()` calls `UserMemoryStore.profile()` when user memory is enabled.
    | `AgentMemoryConfig.max_user_records` | `20` | `0..100`; passed to automatic profile delivery |
    It ranks profile records by kind group (constraints and preferences before goals and facts), then lexical overlap, recency, and stable knowledge ID.

## Notes

- Operation set is exactly `upsert | correct | forget`: there is no `confirm` operation documented although `confirmed_at` and `pending` exist. The source's "confirmación obligatoria" has a status to land on but no documented transition.
- The source says "la extracción incluye `kind=intention`": `kind` is a closed 4-value Literal on both `UserKnowledge` and `UserKnowledgeCandidate`; adding a kind widens a persisted enum and the 8-candidate cap is shared.
- Because the provenance label is model output, the source's rule "solo lo `explicit` o confirmado pasa a `active`" inherits that weakness: evidence gating on "active atoms" is gating on a model-asserted label.
- Line 267 ("nothing reads it yet") is stale relative to wiki/memory/agent-brain.md lines 154-198 (see FW-004): the drain now exists.
