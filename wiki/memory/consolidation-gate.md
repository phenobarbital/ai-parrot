---
title: Consolidation Gate
summary: Pure deterministic gate deciding what may reach a consolidation LLM, with content free receipts (FEAT 942)
---

# Consolidation Gate

## Purpose

The gate decides, without any model call, whether a set of items may reach a consolidation LLM. The rule is: no
admitted cluster, no LLM call. `parrot.memory.gate` is pure: no I/O, no clock, no randomness, and the same items in
any order give the same result.

`UserConsolidator` applies it to one user's active, currently valid knowledge that no schema cites. In the shipped
phases it only gates and records receipts; it calls no LLM. The dream cycle reuses the gate's clustering behind a
flag (see [Dream Cycle](./dream-cycle.md)).

## Public API

- [`run_gate`](ref:parrot.memory.gate.run_gate) — the six stages
- [`connected_components`](ref:parrot.memory.gate.connected_components) — order independent clustering
- [`GateConfig`](ref:parrot.memory.gate.GateConfig) — thresholds and their validator
- [`GateReceipt`](ref:parrot.memory.gate.GateReceipt) — reason code and integer counts
- [`GateResult`](ref:parrot.memory.gate.GateResult) — admitted clusters, attachments and receipts
- [`UserConsolidator`](ref:parrot.memory.user.consolidation.UserConsolidator) — user plane adapter

## Configuration & Parameters

| `AgentMemoryConfig` field | Default | Behavior |
|---|---|---|
| `enable_user_consolidation` | `False` | Runs the gate after background extraction applied at least one record; requires `enable_user_memory` |
| `user_consolidation` | `GateConfig()` | Gate thresholds |
| `user_embedding` | `None` | Opt in vectors used only by the gate; requires `enable_user_consolidation` |

### Thresholds

These are provisional first version defaults. They are not calibrated against real data.

| `GateConfig` field | Default | Meaning |
|---|---:|---|
| `min_new_items` | `3` | Fewer items stop the run at triage |
| `min_support` | `3` | Items a cluster needs |
| `min_sessions` | `2` | Distinct sessions a cluster needs |
| `min_span_days` | `7` | Days between the oldest and newest item |
| `dup_threshold` | `0.92` | Cosine at or above which an item is a duplicate |
| `link_threshold` | `0.75` | Cosine that links two items in a cluster |
| `attach_threshold` | `0.80` | Centroid cosine that attaches a cluster to an anchor |
| `max_clusters` | `5` | Admitted clusters kept per run |
| `max_items` | `200` | Items a caller loads per run; `UserConsolidator` keeps the most recently updated atoms. The gate itself does not truncate |

Every integer must be at least 1, every threshold must lie in (0, 1], and
`link_threshold <= attach_threshold <= dup_threshold`. Unknown keys are rejected.

### Stages and reason codes

| Stage | Reason | Count keys | Ends the run |
|---|---|---|---|
| `triage` | `insufficient_new_evidence` | `items` | yes |
| `triage` | `triaged` | `items` | no |
| `dedup` | `deduplicated` | `items`, `duplicates` | no |
| `cluster` | `clustered` | `items`, `clusters` | no |
| `attach` | `attached` | `clusters`, `attached` | yes, when every cluster attached |
| `admission` | `admitted` | `clusters`, `admitted` | no |
| `admission` | `below_support` | `clusters`, `admitted` | yes |
| `budget` | `within_budget` | `admitted`, `deferred` | no |
| `budget` | `deferred` | `admitted`, `deferred` | no |

Deduplication (the exact `dedup_key` check and the cosine check) and clustering never cross a partition. Equal claims
held in two partitions both survive. Items with vectors cluster by connected components; items without vectors group
by an equal group key. For user knowledge the partition is the record context. The group key is kind plus normalized
key; an unkeyed item without a vector gets a group key unique to itself, so it never clusters with another. The
`dedup_key` of user knowledge hashes kind, normalized key and value, so a fact and a goal with the same unkeyed value
do not collapse. The adapter passes no anchors, since schemas are not shipped.

### Receipts and embeddings

Each executed stage stores one row in `memory_gate_receipts` with the identity triple, a `run_id`, the stage, a reason
code and integer counts. Rows hold no content and no record ids. The `run_id` hashes the input ids and revisions and
the gate configuration; when receipts already exist for it, the run is skipped.

With `user_embedding` set, records without a vector for the current model are embedded in one batch from their
searchable text and stored in `user_knowledge.embedding` and `embedding_model`. These vectors are never used for
recall and are erased with the row. If embedding fails, the run continues without vectors. A consolidation failure is
logged by exception type and never fails the memory write.

## Usage Examples

```python
from parrot.memory.agent_memory.models import AgentMemoryConfig
from parrot.memory.gate import GateConfig

config = AgentMemoryConfig(
    enable_user_memory=True,
    enable_user_consolidation=True,
    user_consolidation=GateConfig(min_span_days=3),
)
```

To calibrate the thresholds, read the receipts of a real deployment:

```sql
SELECT stage, reason, counts, created_at
FROM memory_gate_receipts
WHERE tenant_id = ? AND agent_id = ? AND user_id = ?
ORDER BY created_at, run_id, stage;
```

## Gotchas

- With the default thresholds most users stay below the gate for a while.
- The session key is the session of the first chat storage evidence reference, otherwise the creation date. Several
  sessions on one day then count as one.
- Enabling `user_embedding` does not rerun an unchanged input: the `run_id` does not include the embedding model, and a
  run that degraded to the path without vectors is not repeated until the records or thresholds change.
- Deduplication is applied within one partition only. Equal claims held in two contexts both survive and cluster
  separately, and a duplicate is counted only against a record of the same context.
- Keyed records cannot reach `min_support` without vectors. The store keeps one active record per kind, normalized
  key and context, so a keyed cluster never holds more than one item unless vectors link different records. Keyed
  clusters therefore need `user_embedding`. This is a design limitation: the store and the support rules are unchanged.
- Unkeyed records without a vector never cluster with each other, so each one is a singleton and is not admitted
  alone. Unkeyed records need vectors to form a cluster.
- Clustering compares every pair of vectors in pure Python and the number of records is not capped. It runs in a
  worker thread, but a few hundred records with vectors already take seconds.

### Deployer privacy checklist

The framework supplies mechanisms; these decisions belong to the controller that deploys it.

- [ ] State the legal basis for storing inferred facts and intentions.
- [ ] Write the transparency text a user sees before confirming an inferred fact.
- [ ] Offer the right to object: every capability is off by default and can stay off per agent.
- [ ] Offer erasure: forget deletes the rows and their vectors. Intentions are erased by cancelling them. From
  Phase 3, forget will also erase the schemas built on a forgotten record.
- [ ] Record that embeddings are opt in and used only by the gate.
- [ ] Record that receipts hold no content.

### Phase 3 (not shipped)

The Schema Ledger, the forget to schema cascade and the pre LLM filter for special categories (GDPR art. 9(1)) are not
implemented. Their documentation adds the assumption that a confirmed schema is profiling (art. 4(4)) and the limits
of the keyword lexicon.

## Related

- [Dream Cycle](./dream-cycle.md) — `deterministic_clustering` flag
- [Agent Memory](./agent-memory.md) — configuration keys
- [User Memory](./user-memory.md) — the records the gate reads
