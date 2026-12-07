---
id: F001
query_id: Q020
type: read
intent: "UserKnowledge model: kinds, status values, provenance, revision, supersedes_id, valid_from/expires_at, evidence_refs."
executed_at: 2026-12-03T02:00:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-001]
---

# F001 — UserKnowledge model: the fields the source claims do exist

## Summary

Source claim CONFIRMED: `UserKnowledge` carries `kind` (fact|preference|goal|constraint), `provenance`
(explicit|inferred), `status` (active|pending|superseded|invalidated), `evidence_refs`, `valid_from`,
`expires_at`, `revision`, `supersedes_id`, plus `confirmed_at` and a free `context` map. A model validator
enforces "inferred + active requires confirmed_at". Partly FALSE: the scope key is the triple
`(tenant_id, agent_id, user_id)` — `agent_id` is mandatory — not `(tenant_id, user_id)` as the source states.
There is no `kind=intention` and no `domain` field (only the free `context` dict, max 8 entries).
`UserMemoryReceipt.status` has the five values the source lists.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 71-93
  symbol: `UserKnowledge`
  excerpt: |
    knowledge_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    kind: Literal["fact", "preference", "goal", "constraint"]
    provenance: Literal["explicit", "inferred"]
    evidence_refs: tuple[str, ...] = ()
    status: Literal["active", "pending", "superseded", "invalidated"]
    revision: int = Field(ge=0)
    supersedes_id: str | None = None

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 120-128
  symbol: `UserKnowledge._validate_consistency`
  excerpt: |
    if self.provenance == "inferred" and self.status == "active" and self.confirmed_at is None:
        raise ValueError("inferred knowledge stays pending until confirmed")

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 131-183
  symbol: `UserKnowledgeCandidate`
  excerpt: |
    kind: Literal["fact", "preference", "goal", "constraint"]
    evidence_refs: tuple[str, ...]          # at least one required
    @property
    def initial_status(self) -> Literal["active", "pending"]:
        return "active" if self.provenance == "explicit" else "pending"

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 186-217
  symbol: `UserKnowledgeCommand`
  excerpt: |
    event_id: str = Field(min_length=1, max_length=256)
    knowledge_id: str | None = None
    expected_revision: int | None = Field(default=None, ge=0)
    operation: Literal["upsert", "correct", "forget"] = "upsert"

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 220-227
  symbol: `UserMemoryReceipt`
  excerpt: |
    status: Literal["applied", "duplicate", "conflict", "ignored", "storage_unavailable"]

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 11-16
  symbol: `MAX_EVIDENCE_REFS`
  excerpt: |
    MAX_VALUE_CHARS = 2048
    MAX_CONTEXT_ITEMS = 8
    MAX_EVIDENCE_REFS = 32
    MAX_EVIDENCE_CHARS = 256

## Notes

`MAX_EVIDENCE_REFS = 32` bounds how many refs one record can carry — relevant for a schema's `evidence_refs`.
Command operations are only upsert/correct/forget: see FC-003 for the missing confirm path.
