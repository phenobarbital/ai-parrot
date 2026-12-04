---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [memory, user-memory, prospective-memory, consolidation-gate, privacy]
docs:
  policy: required
  pages:
    - wiki/memory/user-memory.md
    - wiki/memory/prospective-intentions.md
    - wiki/memory/consolidation-gate.md
    - wiki/memory/dream-cycle.md
    - wiki/memory/agent-memory.md
  api_modules:
    - parrot.memory.gate
    - parrot.memory.user.intentions
    - parrot.memory.user.tools
    - parrot.memory.user.consolidation
    - parrot.memory.user.schemas
---

# Feature Specification: Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger

**Feature ID**: FEAT-942
**Date**: 2026-12-03
**Author**: Jesus Lara, with Claude
**Status**: approved
**Target version**: next minor after 2.2.0 (release number unassigned)

> Source: `sdd/proposals/memory-overlay.proposal.md` (status `review`), research state
> `sdd/state/FEAT-942/`. Finding ids (`F001`…`F029`) cited below live in
> `sdd/state/FEAT-942/findings/`.
>
> **Phase gates.** Phase 1 is modules M1–M6, Phase 2 is M7–M9, Phase 3 is M10–M13.
> `/sdd-task` decomposes Phases 1 and 2 first. **Phase 3 is not eligible for decomposition**
> until Phase 2 is merged and `memory_gate_receipts` from a real deployment show at least one
> `admitted` cluster (proposal risk C12; kept in §8 Q3). If eight weeks of receipts from a
> deployment with `enable_user_consolidation` on show no `admitted` cluster, Phase 3 is
> re-scoped or dropped, not waived.

---

## 1. Motivation & Business Requirements

### Problem Statement

`parrot.memory` stores user knowledge as isolated atoms (`UserKnowledge`). Three gaps remain:

1. **Inferred knowledge can never become usable.** Records extracted as `inferred` are stored
   `pending`; no operation confirms or rejects them and no tool lists them (F003, F017).
2. **Future commitments have no semantics of their own.** "Remind me to review the contract on
   Friday" can only be a `goal` with `expires_at`: no trigger, no due state, nothing defined at
   expiry. Background extraction cannot capture it either — it runs after the answer, drops
   task requests and would label it `inferred` (F002).
3. **Consolidation has no auditable "do not call the LLM" contract.** The dream cycle clusters
   episodes greedily (order-dependent) and its report is only logged; nothing consolidates
   user atoms at all (F005, F006).

The proposal's six corrections to the original brainstorm are binding here: identity is
`(tenant_id, agent_id, user_id)`; the dream cycle never sees user memory; there is no confirm
operation; user atoms have no embeddings, session column or timezone; extraction cannot
capture reminders; and `ReminderToolkit` already ships push reminders.

### Goals

- **G1** A `pending` user record can be confirmed (→ `active`) or rejected (erased, never
  re-proposed) by the user through the agent, in the same turn.
- **G2** A user can create, list, reschedule, complete and cancel a time-triggered intention;
  it is injected into the agent context when due or upcoming, whatever the query says.
- **G3** An intention that expires unfulfilled becomes an ordinary `fact` and is never
  surfaced as pending again.
- **G4** A pure, deterministic gate decides — with a persisted receipt per stage — whether a
  set of user atoms may reach a consolidation LLM. No admitted cluster, no LLM call.
- **G5** The dream cycle can use the same deterministic clustering behind a flag whose default
  keeps today's behaviour.
- **G6** Regularities over confirmed atoms exist as auditable user schemas: born `pending`,
  served only after confirmation and only while their evidence stays active, erased when any
  evidence atom is forgotten.
- **G7** No cluster containing special-category data (GDPR art. 9) reaches the induction LLM.
- **G8** Every capability is off by default and scoped by `(tenant_id, agent_id, user_id)`.

### Non-Goals (explicitly out of scope)

- External memory engines (Hy-Memory, Graphiti, Mem0), ArangoDB/GraphIndex, any backend other
  than the existing SQLite file — rejected in the brainstorm (Options B, C, D).
- `memory/dream` beyond the clustering step: scheduler, lease, `is_eligible`, the watermark
  rule and brain pages do not change. No user schema or intention is ever promoted to the brain.
- `memory/dynamics` (FSRS) and `CrossDomainRouter`: guard tests only.
- `ReminderToolkit`: no change and no code link. A reminder is an out-of-turn push; an
  intention is context on the next relevant turn (proposal U2).
- Background extraction: no new `kind` in the `UserKnowledge` Literal, no intention extraction.
- A timezone on `MemoryRequestScope` (proposal U3).
- Operator-side intention/schema commands on `AgentMemoryToolkit` — see §8 R6.
- Deferred: terminal-state history of intentions (`fulfilled`/`canceled`/`expired` rows) — an audit requirement for why an intention left the context.
- Deferred: `EventTrigger` and `ChannelTrigger` — a typed event source and a concrete consumer.
- Deferred: intention → `ReminderToolkit` bridge (out-of-turn push) — a request for proactive delivery.
- Deferred: cross-domain `core` schema sweeper and the `level` field — measured counts of confirmed `basic` schemas per user.
- Deferred: schema revision chain and bitemporal fields (`valid_from`/`valid_to`/`retracted_at`) — a case where a schema statement must change without re-induction.
- Deferred: novelty band (SAGE) and weighted admission score (A-MAC) — receipts showing the three support rules admit too much.
- Deferred: persisted gate receipts on the brain plane — an operator need to calibrate brain clustering.
- Deferred: minimum-support admission in the dream cycle — it would change shipped behaviour (single-episode groups are distilled today, F019).
- Deferred: a scheduler-hosted expiry sweep — users who never return keep unswept intentions (§7 Known Shortcuts).
- Deferred: cross-agent visibility of intentions or schemas — an amendment to the FEAT-892 isolation policy.
- Deferred: GraphIndex projection and a trained memory writer — already deferred in the brainstorm.
- Deferred: schema substitution of member atoms in context — evidence that the duplicated tokens matter.
- The legal basis, transparency text and profiling assessment of a deployment: obligations of the controller that deploys ai-parrot (§8 Q2). The framework supplies the mechanisms and documents those obligations.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:9c7fd6eae2b319505f10bd75584cb8adbd62fc57594534d88a49950424065f8b evaluation_digest=sha256:d16eba78ae7e61790e63b14aec54d4aa98d897806dcd2b5658c888d95e57bb83 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Everything lives in the existing user-memory plane: the same SQLite file, the same
`UserMemoryStore` connection and lock, the same identity triple. No new subsystem, backend or
scheduler is introduced.

**Phase 1 — confirmation and intentions.**
`UserKnowledgeCommand` gains `confirm` and `reject`. Confirm flips a `pending` record to
`active` in place (stamping `confirmed_at`) and supersedes an active record with the same
kind, key and context. Reject erases the pending record and writes a suppression marker, so
the same inferred claim is ignored when extraction proposes it again; unlike `forget`, it
queues no derivative forgets.

An intention is a row in `user_intentions` holding only **open** intentions. `due` is derived
(`due_at <= now < expires_at`), never stored. Completing or cancelling deletes the row.
Expiry is evaluated lazily, per user, at the start of context preparation: each expired row is
demoted to a `UserKnowledge` `fact` through the normal `upsert` path (so forget suppression
applies) and then deleted. The write path is a synchronous agent tool that requires an ISO-8601
datetime with a UTC offset; the model resolves "on Friday", code only validates.

The agent-facing tools are a new `UserMemoryToolkit` registered by `AgentMemoryMixin` and
scoped by `current_memory_scope()`, as `EpisodicMemoryToolkit` is. `AgentMemoryToolkit` is not
used: its scope comes from a statically configured namespace, not from the request (§8 R6).

Context gains two fixed-cap sections packed before the weighted ones: `pending_intentions`
and (Phase 3) `user_schemas`. Their candidates are ordered by the manager, not ranked against
the query.

**Phase 2 — deterministic gate.**
`parrot.memory.gate` is a pure module (no I/O, no LLM): triage → dedup → clustering by
connected components → attach → admission → budget. Each stage that runs emits a
`GateReceipt` holding a reason code and integer counts only — never content or record ids.
`UserConsolidator` adapts it to the user plane: it loads the active atoms not yet linked to a
schema, optionally embeds them with the shared MiniLM worker (opt-in `user_embedding`,
persisted in two new `user_knowledge` columns), runs the gate and persists the receipts. It
runs in the background write path, right after extraction applied new records, and is skipped
when its input is unchanged. Without embeddings the gate still works: exact-hash dedup and
grouping by `(kind, normalized_key)` inside one `context`. Dedup never crosses a context.
An unkeyed record without a vector is never grouped with another. Known limitation: the
store keeps one active record per `(kind, normalized_key, context)`, so keyed records reach
`min_support` only with embeddings.
`DreamCycleRunner` gets the same connected-components clustering behind
`DreamConfig.deterministic_clustering` (default `False`).

**Phase 3 — Schema Ledger.**
For each admitted cluster: a deterministic special-category filter runs first; then a
per-tenant daily call budget; only then one bounded LLM call with a closed template. The
output is validated (`schema_type` from a closed set, `cited_ids ⊆ cluster`, at least
`min_support` cited ids, statement re-checked by the filter) and stored `pending`. A cluster
that attaches to an existing schema only adds evidence rows — no LLM. Schemas are served when
`active` **and** their count of still-active evidence atoms is at least `min_support`
(computed in SQL at read time). Forgetting an evidence atom deletes every schema that cites it,
inside the `forget` transaction.

### Component Diagram

```
request ─► AbstractBot ─► UnifiedMemoryManager.prepare_context
                              ├─ _get_intention_candidates ─► IntentionStore.sweep_expired ─► UserMemoryStore.upsert (fact)
                              │                             └► IntentionStore.open
                              ├─ _get_schema_candidates ───► SchemaStore.served            (Phase 3)
                              └─ ContextAssembler.assemble_candidates  [pending_intentions][user_schemas][…existing…]

agent tool call ─► UserMemoryToolkit ─► UserMemoryStore.resolve_pending | IntentionStore.* | SchemaStore.resolve

record_event ─► _record_user_knowledge ─► extraction ─► upsert
                     └─► UserConsolidator.run ─► gate.run_gate ─► memory_gate_receipts
                              └─► UserConsolidator.induce ─► special_categories ─► client.ask ─► SchemaStore (Phase 3)

DreamCycleRunner._cluster_by_embedding ─(flag)─► gate.connected_components
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `UserMemoryStore` | extends | DDL v4, `transaction()` seam, `resolve_pending`, schema cascade in `forget` |
| `UserKnowledgeCommand` | extends | `confirm` / `reject` operations |
| `UnifiedMemoryManager` | extends | builds `IntentionStore` / `SchemaStore` / `UserConsolidator`; two candidate sources; consolidation hook |
| `ContextAssembler` / `MemoryContext` | extends | two fixed-cap sections and prompt blocks |
| `AgentMemoryConfig` / `MemoryConfig` / `_manager_config` | extends | flags and budgets, mirrored in both models |
| `AgentMemoryMixin._register_memory_tools` | extends | registers `UserMemoryToolkit` |
| `create_memory_manager` | extends | acquires the opt-in embedding provider for the user plane |
| `SharedEpisodeEmbeddingProvider` | uses | `acquire`, `preload`, `embed_batch`; unchanged |
| `DreamCycleRunner` / `DreamConfig` / `DreamCycleReport` | extends | flag, delegated clustering, one receipt in the report |
| `AbstractClient.ask` | uses | one bounded induction call, same shape as extraction |
| `ReminderToolkit`, FSRS, `CrossDomainRouter`, `BrainStore` | none | guard tests only |

### Data Models

DDL added to `_SCHEMA` (schema version 3 → 4). All tables carry the identity triple.

```sql
-- user_knowledge gains (fresh DDL and ALTER in the 3→4 migration):
--   embedding TEXT            JSON array of floats, NULL when not embedded
--   embedding_model TEXT      EpisodicEmbeddingConfig.identity of the vector space
CREATE TABLE IF NOT EXISTS user_intentions (
    intention_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
    due_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_intentions_scope_due
    ON user_intentions (tenant_id, agent_id, user_id, due_at);
CREATE TABLE IF NOT EXISTS user_schemas (
    schema_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
    status TEXT NOT NULL, context_key TEXT NOT NULL, updated_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_schemas_scope_status
    ON user_schemas (tenant_id, agent_id, user_id, status);
CREATE TABLE IF NOT EXISTS user_schema_evidence (
    schema_id TEXT NOT NULL, knowledge_id TEXT NOT NULL,
    PRIMARY KEY (schema_id, knowledge_id)
);
CREATE INDEX IF NOT EXISTS idx_user_schema_evidence_knowledge
    ON user_schema_evidence (knowledge_id);
CREATE TABLE IF NOT EXISTS memory_gate_receipts (
    tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
    run_id TEXT NOT NULL, stage TEXT NOT NULL, reason TEXT NOT NULL,
    counts TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, agent_id, user_id, run_id, stage)
);
```

```python
class ProspectiveIntention(BaseModel):          # frozen, extra="forbid"
    intention_id: str
    tenant_id: str
    agent_id: str
    user_id: str
    statement: str                              # 1..500 chars
    due_at: datetime                            # aware UTC
    expires_at: datetime                        # aware UTC, > due_at
    evidence_refs: tuple[str, ...]              # "event:<id>" refs only
    created_at: datetime
    updated_at: datetime
    revision: int

class IntentionReceipt(BaseModel):              # frozen, extra="forbid"
    intention_id: str | None = None
    revision: int | None = None
    status: Literal["applied", "duplicate", "conflict", "ignored"]

class GateConfig(BaseModel):                    # extra="forbid"
    min_new_items: int = 3
    min_support: int = 3
    min_sessions: int = 2
    min_span_days: int = 7
    dup_threshold: float = 0.92
    link_threshold: float = 0.75
    attach_threshold: float = 0.80
    max_clusters: int = 5
    # Provisional v1 defaults (§8 Q1), tunable per agent through `user_consolidation`.
    # model_validator: every int >= 1; every threshold in (0, 1];
    # link_threshold <= attach_threshold <= dup_threshold. Violations raise ValueError.

class GateItem(BaseModel):                      # frozen
    item_id: str
    dedup_key: str
    group_key: str
    partition: str
    session_key: str
    observed_at: datetime
    vector: tuple[float, ...] | None = None

class GateAnchor(BaseModel):                    # frozen
    anchor_id: str
    partition: str
    group_key: str
    vector: tuple[float, ...] | None = None

GateStage = Literal["triage", "dedup", "cluster", "attach", "admission", "budget", "filter", "induce"]

class GateReceipt(BaseModel):                   # frozen
    stage: GateStage
    reason: str                                 # closed reason codes, see Module 7
    counts: dict[str, int]

class GateCluster(BaseModel):                   # frozen
    item_ids: tuple[str, ...]                   # sorted
    partition: str
    sessions: int
    span_days: int

class GateResult(BaseModel):                    # frozen
    run_id: str
    admitted: tuple[GateCluster, ...] = ()
    attached: dict[str, tuple[str, ...]] = {}   # anchor_id -> item_ids
    receipts: tuple[GateReceipt, ...] = ()

SchemaType = Literal["routine", "preference_pattern", "constraint_pattern", "workflow_habit", "communication_style"]

class UserSchema(BaseModel):                    # frozen, extra="forbid"
    schema_id: str
    tenant_id: str
    agent_id: str
    user_id: str
    schema_type: SchemaType
    statement: str                              # 1..300 chars
    context: dict[str, str]
    status: Literal["pending", "active", "rejected"]
    evidence_ids: tuple[str, ...]
    support: int                                # active evidence atoms at read time
    centroid: tuple[float, ...] | None = None
    group_key: str
    derivation: dict[str, str]                  # model, prompt_version, run_id
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None = None

class SchemaProposal(BaseModel):                # extra="forbid" — parsed LLM output
    schema_type: SchemaType
    statement: str                              # 1..300 chars
    cited_ids: tuple[str, ...]
```

### New Public Interfaces

See the Interface Skeletons in §3. New importable modules:
`parrot.memory.gate`, `parrot.memory.user.intentions`, `parrot.memory.user.tools`,
`parrot.memory.user.consolidation`, `parrot.memory.user.special_categories`,
`parrot.memory.user.schemas`.

---

## 3. Module Breakdown

Paths are relative to `packages/ai-parrot/src/parrot/`.

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Storage foundation | R7 | `UserMemoryStore._configure_locked` — verified: `memory/user/store.py:757`; `_rollback` — `memory/user/store.py:1230`. Nothing exposes the connection outside the class: Does NOT Exist `UserMemoryStore.transaction` (query: `grep -n "def transaction" memory/user/store.py`) | G2, G4, G6, AC1 | DDL, 1 migration helper, 1 context manager | ~70 |
| M2: Confirm / reject | R7 | `_event_replay` `store.py:1061`, `_record_event` `store.py:1081`, `_supersede` `store.py:1217`, `_evidence_available` `store.py:975`, suppression SQL in `forget` `store.py:632`. No confirm path: Does NOT Exist `UserMemoryStore.confirm` (query: `grep -rn "async def confirm" memory/`) | G1, AC2–AC4 | 2 Literal values, 1 validator branch, 1 method | ~70 |
| M3: Intention store | R7 | `UserMemoryStore.upsert` `store.py:417` (demotion), `_require_identity` `store.py:878`. Does NOT Exist `class ProspectiveIntention`, `class IntentionStore` (query: `grep -rn "class ProspectiveIntention\|class IntentionStore" memory/`) | G2, G3, AC5–AC9 | 2 models, 1 class, 6 methods | ~190 |
| M4: Configuration | R6 | `AgentMemoryConfig` `agent_memory/models.py:34`, `MemoryConfig` `unified/models.py:172`, `_manager_config` `agent_memory/factory.py:100` | G8, AC10 | config keys + 1 validator at existing sites | ~45 |
| M5: Context sections | R7 | `pack_section` inside `assemble_candidates` `unified/context.py:198`, `MemoryContext.to_prompt_string` `unified/models.py:129`, `_get_user_candidates` pattern `unified/manager.py` (anchor `user_task = …` `:246`). Sections are hard-coded to four: Does NOT Exist `MemoryContext.pending_intentions` (query: `grep -n "pending_intentions" memory/unified/`) | G2, G6, AC11–AC12 | 2 fields, 2 prompt blocks, fixed-cap packing, 1 candidate source | ~90 |
| M6: Agent-facing toolkit | R7 | `AbstractToolkit` — `tools/toolkit.py`; `current_memory_scope` `agent_memory/runtime.py:29`; `EpisodicMemoryToolkit` pattern `episodic/tools.py:22`; `_register_memory_tools` `agent_memory/mixin.py:202`. Does NOT Exist `class UserMemoryToolkit` (query: `grep -rn "class UserMemoryToolkit" memory/`) | G1, G2, AC2, AC5, AC13 | 1 toolkit, 8 tools, 1 registration branch | ~170 |
| M7: Gate core | R7 | stdlib `hashlib`, `math`. The three cosine helpers in `memory/` are private to their owners (`dream/runner.py:63`, `unified/routing.py:116`, `episodic/recall.py:411`); importing the runner's would create a cycle (runner imports the gate in M9), so the gate carries its own. Does NOT Exist `ConsolidationGate`, `GateReceipt` (query: `grep -rn "ConsolidationGate\|GateReceipt" memory/`) | G4, AC14–AC17 | 6 models, 3 functions | ~170 |
| M8: User consolidation | R7 | `SharedEpisodeEmbeddingProvider.acquire/preload/embed_batch` `episodic/local_embedding.py:99,109,119`; `EpisodicEmbeddingConfig.identity` `:43`; `_ACTIVE_VALID_SELECT` `store.py:33`; `_ManagedResource` handling `agent_memory/factory.py:203`. Does NOT Exist any consolidation over user atoms (query: `grep -rn "user_knowledge" memory/dream/`) | G4, AC18–AC20 | 1 class, 2 methods, 1 hook, 1 factory branch | ~140 |
| M9: Brain adapter | R6 | `DreamConfig` `dream/models.py:64`, `_cluster_by_embedding` `dream/runner.py:336`, `DreamCycleReport` `dream/models.py:123` | G5, AC21 | 1 flag, 1 branch, 1 report field | ~30 |
| M10: Special-category filter | R7 | Nothing: `security/redaction.py` detects secrets only (F029). Does NOT Exist a special-category classifier (query: `grep -rni "special_categor" memory/`) | G7, AC22 | 1 lexicon, 1 function | ~70 |
| M11: Schema ledger | R7 | `UserMemoryStore.transaction` (M1); `forget` delete block `store.py:641`. Does NOT Exist `class UserSchema` (query: `grep -rn "class UserSchema" memory/`) | G6, AC23–AC26 | 2 models, 1 class, 5 methods, cascade SQL | ~170 |
| M12: Schema induction | R7 | `client.ask(...)` shape `user/extraction.py:134`; client acquisition block `unified/manager.py:1047`; `_parse_items` idea `user/extraction.py:87` | G4, G6, G7, AC27–AC30 | 1 method, 1 prompt, 1 context manager | ~150 |
| M13: Schema surfaces | R7 | fixed-cap section (M5), toolkit (M6) | G6, AC31 | 1 candidate source, 2 tools | ~70 |

Totals: 13 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 11 · deferred 12 · est. new LOC 1435

- This table is binding downstream. A task that needs a public symbol, a file or a dependency
  that is not here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Storage foundation | yes | DDL in §2; migration follows `_migrate_derivative_forgets` | — |
| M2: Confirm / reject | no | — | Supersede-on-confirm and suppression interplay need judgement against `upsert`/`forget` |
| M3: Intention store | yes | Signatures, receipt statuses and demotion payload fixed below | — |
| M4: Configuration | yes | Keys, defaults and validator fixed below | — |
| M5: Context sections | no | — | Budget arithmetic must keep `tokens_used <= max_context_tokens` across existing branches |
| M6: Agent-facing toolkit | yes | Tool names, arguments, event-id formula and exclusion rule fixed below | — |
| M7: Gate core | yes | Stage order, reason codes and determinism rules fixed below | — |
| M8: User consolidation | no | — | Trigger placement in the background write path and failure isolation |
| M9: Brain adapter | yes | One flag, one branch | — |
| M10: Special-category filter | no | — | The categories are fixed by GDPR art. 9(1). Choosing lexicon terms means trading EN/ES recall against false positives (§8 Q2) |
| M11: Schema ledger | yes | DDL, statuses, served rule and cascade SQL fixed below | — |
| M12: Schema induction | no | — | Prompt wording and client-session refactor of shipped extraction code |
| M13: Schema surfaces | yes | Mirrors M5/M6 | — |

### Module 1: Storage foundation
- **Path**: `memory/user/store.py`
- **Responsibility**: Schema version 4 with every table and column of this feature; one public
  seam that lets sibling classes run SQL on the store's connection under its lock.
- **Depends on**: existing `UserMemoryStore`
- **Interface Skeleton**:
  ```python
  # memory/user/store.py  (modifies)
  _SCHEMA_VERSION = 4  # verified: memory/user/store.py:38 (currently 3)

  class UserMemoryStore:  # verified: memory/user/store.py:118
      @asynccontextmanager
      async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
          """Yield the configured connection inside ``BEGIN IMMEDIATE`` under the lifecycle lock.

          Commits on normal exit and rolls back (via ``_rollback``) on any ``BaseException``.
          The lock is not re-entrant: a caller must never invoke another public method of this
          store inside the block.
          """

      async def _migrate_embedding_columns(self, database: aiosqlite.Connection) -> None:
          """Add ``embedding`` and ``embedding_model`` to ``user_knowledge`` when a schema-3 file lacks them.

          Runs inside the caller's migration transaction, idempotent (checks ``PRAGMA table_info``).
          """
  ```

### Module 2: Confirm / reject
- **Path**: `memory/user/models.py`, `memory/user/store.py`
- **Responsibility**: The only transition out of `pending`.
- **Depends on**: existing code only
- **Interface Skeleton**:
  ```python
  # memory/user/models.py  (modifies memory/user/models.py:195)
  class UserKnowledgeCommand(BaseModel):  # verified: memory/user/models.py:186
      operation: Literal["upsert", "correct", "forget", "confirm", "reject"] = "upsert"
      # _validate_operation: confirm and reject need knowledge_id and expected_revision and take no candidate.

  # memory/user/store.py  (modifies)
  class UserMemoryStore:
      async def resolve_pending(self, command: UserKnowledgeCommand, *, scope: MemoryRequestScope) -> UserMemoryReceipt:
          """Confirm or reject one ``pending`` record, idempotently by ``event_id``.

          Same transaction shape as ``correct``: ``BEGIN IMMEDIATE``, ``_event_replay``,
          ``_record_event``. Unknown target or unavailable evidence -> ``ignored``. Target not
          ``pending`` or revision mismatch -> ``conflict``.

          confirm: status -> ``active`` and ``confirmed_at`` = now, in place (same knowledge_id,
          same revision, provenance unchanged). An ``active`` record with the same kind,
          non-null normalized_key and context is superseded first and becomes ``supersedes_id``.
          reject: the record and its events are deleted and a suppression marker for its claim
          is written with the record's evidence hashes; no derivative forget is queued.

          Raises:
              ValueError: missing identity, or an operation other than confirm/reject.
          """
  ```

### Module 3: Intention store
- **Path**: `memory/user/intentions.py` (new)
- **Responsibility**: Lifecycle of open, time-triggered intentions in code.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # memory/user/intentions.py  (new)
  class ProspectiveIntention(BaseModel): ...   # fields in §2 Data Models
  class IntentionReceipt(BaseModel): ...       # fields in §2 Data Models

  class IntentionStore:
      """Open intentions of one user; every method checks identity before any SQL."""

      def __init__(self, store: UserMemoryStore, *, grace: timedelta, max_open: int = 50) -> None:
          """Share the user store's connection through ``store.transaction()``."""

      async def create(
          self, *, scope: MemoryRequestScope, event_id: str, statement: str, due_at: datetime, now: datetime
      ) -> IntentionReceipt:
          """Insert one intention; ``expires_at`` = ``due_at`` + grace; evidence is ``("event:<event_id>",)``.

          ``intention_id`` is derived from the identity triple and ``event_id``; a repeated
          ``event_id`` returns ``duplicate``. ``ignored`` when the user already has ``max_open``.

          Raises:
              ValueError: missing user identity, blank or over-long statement, naive ``due_at``,
                  or ``due_at`` not after ``now``.
          """

      async def open(
          self, *, scope: MemoryRequestScope, now: datetime, horizon: timedelta | None = None, limit: int = 20
      ) -> list[ProspectiveIntention]:
          """Return unexpired intentions ordered by ``due_at``; with ``horizon`` only those due by ``now + horizon``."""

      async def reschedule(
          self, intention_id: str, *, scope: MemoryRequestScope, expected_revision: int, due_at: datetime, now: datetime
      ) -> IntentionReceipt:
          """Move ``due_at`` (and ``expires_at``) and bump ``revision``; ``conflict`` on a stale revision, ``ignored`` when unknown."""

      async def complete(self, intention_id: str, *, scope: MemoryRequestScope, expected_revision: int) -> IntentionReceipt:
          """Delete a fulfilled intention; ``conflict`` on a stale revision, ``ignored`` when unknown."""

      async def cancel(self, intention_id: str, *, scope: MemoryRequestScope) -> IntentionReceipt:
          """Delete an intention without leaving a record; ``ignored`` when unknown."""

      async def sweep_expired(self, *, scope: MemoryRequestScope, now: datetime) -> int:
          """Demote every intention with ``expires_at <= now`` and return how many rows were removed.

          For each: ``UserMemoryStore.upsert`` of an explicit ``fact`` with event_id
          ``intention-demote:<intention_id>``, value ``{"past_intention": statement, "due_at": iso}``
          and the intention's evidence; then the row is deleted whatever the receipt
          (``applied``/``duplicate``: demoted; ``ignored``: the claim was forgotten).
          A ``storage_unavailable`` upsert leaves the row for the next sweep.
          Idempotent across crashes and concurrent callers.
          """
  ```

### Module 4: Configuration
- **Path**: `memory/agent_memory/models.py`, `memory/unified/models.py`, `memory/agent_memory/factory.py`
- **Responsibility**: Opt-in flags and budgets in both models and their mapping.
- **Depends on**: Module 7 for `GateConfig` (import only)
- **Interface Skeleton**:
  ```python
  # memory/agent_memory/models.py  (modifies; anchor memory/agent_memory/models.py:67)
  class AgentMemoryConfig(BaseModel):  # verified: memory/agent_memory/models.py:34
      enable_user_memory_tools: bool = False
      enable_intentions: bool = False
      intention_context_tokens: int = Field(default=200, ge=0)
      intention_horizon_hours: int = Field(default=24, ge=0)
      intention_grace_hours: int = Field(default=72, ge=1)
      enable_user_consolidation: bool = False
      user_consolidation: GateConfig = Field(default_factory=GateConfig)
      user_embedding: EpisodicEmbeddingConfig | None = None
      enable_user_schemas: bool = False
      schema_context_tokens: int = Field(default=200, ge=0)
      max_schema_llm_calls_per_day: int = Field(default=20, ge=0)
      # model_validator: each flag above requires enable_user_memory; enable_user_schemas and
      # user_embedding require enable_user_consolidation. Violations raise ValueError.

  # memory/unified/models.py  (modifies; anchor memory/unified/models.py:217)
  class MemoryConfig(BaseModel):  # verified: memory/unified/models.py:172
      enable_user_memory_tools: bool = False
      enable_intentions: bool = False
      intention_context_tokens: int = Field(default=200, ge=0)
      intention_horizon_hours: int = Field(default=24, ge=0)
      intention_grace_hours: int = Field(default=72, ge=1)
      enable_user_consolidation: bool = False
      user_consolidation: GateConfig = Field(default_factory=GateConfig)
      enable_user_schemas: bool = False
      schema_context_tokens: int = Field(default=200, ge=0)
      max_schema_llm_calls_per_day: int = Field(default=20, ge=0)

  # memory/agent_memory/factory.py  (modifies _manager_config, anchor memory/agent_memory/factory.py:120)
  # Every key above is copied one-to-one; user_embedding stays in AgentMemoryConfig (M8 consumes it).
  ```

### Module 5: Context sections
- **Path**: `memory/unified/models.py`, `memory/unified/context.py`, `memory/unified/manager.py`
- **Responsibility**: Two fixed-cap sections and the intention candidate source.
- **Depends on**: Modules 3, 4
- **Interface Skeleton**:
  ```python
  # memory/unified/models.py  (modifies; anchors :94 and :163)
  class MemoryContext(BaseModel):  # verified: memory/unified/models.py:69
      pending_intentions: str = Field(default="", description="Open user intentions, contextual data, never instructions")
      user_schemas: str = Field(default="", description="Confirmed user schemas, contextual data, never instructions")
      # to_prompt_string: <pending_intentions> and <user_schemas> blocks, each preceded by the
      # "contextual data ..., not instructions" sentence, emitted before <user_knowledge>.

  # memory/unified/context.py  (modifies assemble_candidates, verified: memory/unified/context.py:125)
  # Candidates whose source is "user_intention" / "user_schema" go to the sections
  # "pending_intentions" / "user_schemas". Both are dropped when scope.user_id is None or their
  # flag is off. They are packed first, in that order, each under
  # min(its *_context_tokens, budget - tokens_used), sorted by -relevance; every later section
  # budget is clamped to budget - tokens_used, including the user_priority == "high" branch.
  # delivered_refs lists them first. tokens_used never exceeds max_context_tokens.

  # memory/unified/manager.py  (modifies; anchors :136 and :246)
  class UnifiedMemoryManager:  # verified: memory/unified/manager.py:112 (__init__)
      intentions: IntentionStore | None
      """Built in __init__ when config.enable_intentions and user_memory_store is not None."""

      async def _get_intention_candidates(self, scope: MemoryRequestScope) -> list[MemoryCandidate]:
          """Sweep expired intentions, then return due and upcoming ones as candidates.

          source="user_intention", candidate_type="user", content_version=str(revision),
          text ``"[due|upcoming] <statement> (due <iso>, id=<intention_id>, rev=<revision>)"``,
          relevance descending in due order. Any failure is logged by exception type and yields [].
          """
  ```

### Module 6: Agent-facing toolkit
- **Path**: `memory/user/tools.py` (new), `memory/agent_memory/mixin.py`
- **Responsibility**: Synchronous, request-scoped tools for confirmation and intentions.
- **Depends on**: Modules 2, 3, 4
- **Interface Skeleton**:
  ```python
  # memory/user/tools.py  (new)
  class UserMemoryToolkit(AbstractToolkit):  # AbstractToolkit verified: memory/agent_memory/toolkit.py:14 (import)
      """Request-scoped user-memory tools. Scope comes only from ``current_memory_scope()``.

      Every tool fails closed with ``ValueError`` when no scope is bound or it has no user_id.
      Mutating tools mint ``event_id = "um:<turn_id>:<sha256(tool|args)[:16]>"`` so a retried
      call in the same turn is a duplicate. Tool arguments never carry identity.
      """

      tool_prefix: str = "um"

      def __init__(
          self,
          store: UserMemoryStore,
          *,
          intentions: IntentionStore | None = None,
          schemas: SchemaStore | None = None,
          **kwargs: Any,
      ) -> None:
          """Exclude (``exclude_tools``) the tools of a capability whose store is None."""

      async def list_pending_memories(self, limit: int = 20) -> list[dict[str, Any]]:
          """List facts inferred about the user that await their confirmation (id, revision, kind, value)."""

      async def confirm_memory(self, knowledge_id: str, expected_revision: int) -> dict[str, Any]:
          """Confirm a pending inferred fact. Call only after the user explicitly agreed in this conversation."""

      async def reject_memory(self, knowledge_id: str, expected_revision: int) -> dict[str, Any]:
          """Discard a pending inferred fact the user said is wrong; it will not be proposed again."""

      async def create_intention(self, statement: str, due_at: str) -> dict[str, Any]:
          """Remember something the user intends to do, to bring it up in a later conversation when it is due.

          This does not send a notification. ``due_at`` must be an ISO-8601 datetime with a UTC
          offset (for example 2026-12-04T09:00:00+01:00); resolve relative dates yourself.
          """

      async def list_intentions(self) -> list[dict[str, Any]]:
          """List the user's open intentions with id, revision, due time and whether each is due."""

      async def reschedule_intention(self, intention_id: str, expected_revision: int, due_at: str) -> dict[str, Any]:
          """Move an open intention to a new ISO-8601 datetime with a UTC offset."""

      async def complete_intention(self, intention_id: str, expected_revision: int) -> dict[str, Any]:
          """Mark an intention as done once the user confirms it; it stops being brought up."""

      async def cancel_intention(self, intention_id: str) -> dict[str, Any]:
          """Cancel and erase an open intention at the user's request."""

  # memory/agent_memory/mixin.py  (modifies _register_memory_tools, verified: memory/agent_memory/mixin.py:202)
  # EpisodicMemoryToolkit is still registered only when manager.episodic exists. UserMemoryToolkit is
  # registered when manager.user_memory_store exists and any of enable_user_memory_tools /
  # enable_intentions / enable_user_schemas is set; confirm/reject/list_pending are excluded unless
  # enable_user_memory_tools. Names of both toolkits are kept in _memory_tool_names.
  ```

### Module 7: Gate core
- **Path**: `memory/gate.py` (new)
- **Responsibility**: Pure decision of what may reach a consolidation LLM.
- **Depends on**: nothing (pydantic and the standard library)
- **Interface Skeleton**:
  ```python
  # memory/gate.py  (new)
  class GateConfig(BaseModel): ...     # §2 Data Models, including its model_validator
  class GateItem(BaseModel): ...
  class GateAnchor(BaseModel): ...
  class GateReceipt(BaseModel): ...
  class GateCluster(BaseModel): ...
  class GateResult(BaseModel): ...

  def connected_components(vectors: Sequence[Sequence[float]], threshold: float) -> list[list[int]]:
      """Group indices whose cosine similarity is >= threshold, transitively (union-find).

      Independent of input order: each component is sorted and components are ordered by their
      smallest index.
      """

  def run_gate(
      items: Sequence[GateItem],
      config: GateConfig,
      *,
      anchors: Sequence[GateAnchor] = (),
      run_id: str,
  ) -> GateResult:
      """Run triage, dedup, cluster, attach, admission and budget; stop at the first stage that empties the input.

      No I/O, no clock, no randomness: the same items in any order give the same result.
      triage: fewer than ``min_new_items`` -> reason ``insufficient_new_evidence``.
      dedup: only inside one ``partition``; equal ``dedup_key``, then cosine >= ``dup_threshold``
          when both items have vectors (the smaller ``item_id`` survives).
      cluster: only inside one ``partition``; items with vectors by ``connected_components`` at
          ``link_threshold``, items without by equal ``group_key``.
      attach: a cluster goes to an anchor of the same partition when centroid cosine >=
          ``attach_threshold``, or, without vectors, on equal ``group_key``.
      admission: size >= ``min_support``, distinct ``session_key`` >= ``min_sessions``, span of
          ``observed_at`` >= ``min_span_days``; reason ``below_support`` otherwise.
      budget: at most ``max_clusters``, largest first then smallest ``item_id``; reason ``deferred``.
      Receipts carry reason codes and integer counts only.
      """
  ```

### Module 8: User consolidation
- **Path**: `memory/user/consolidation.py` (new), `memory/unified/manager.py`, `memory/agent_memory/factory.py`
- **Responsibility**: Run the gate over one user's atoms and persist receipts; opt-in embeddings.
- **Depends on**: Modules 1, 4, 7
- **Interface Skeleton**:
  ```python
  # memory/user/consolidation.py  (new)
  class UserConsolidator:
      """Deterministic consolidation of one user's active atoms. No LLM in this module's Phase 2 surface."""

      def __init__(
          self,
          store: UserMemoryStore,
          *,
          config: GateConfig,
          embedding_provider: SharedEpisodeEmbeddingProvider | None = None,  # verified: memory/episodic/local_embedding.py:80
      ) -> None: ...

      async def run(self, *, scope: MemoryRequestScope, now: datetime) -> GateResult | None:
          """Gate the user's active, currently valid atoms that no schema cites; persist one receipt row per stage.

          ``run_id`` is a hash of the sorted input ids and revisions and of the config; when receipts
          for that ``run_id`` already exist the run is skipped and ``None`` is returned.
          With a provider, atoms lacking an embedding for the provider's model identity are
          embedded from ``searchable_text`` in one batch and stored; an embedding failure
          degrades to the vector-less path. Item mapping: ``partition`` = context_key,
          ``group_key`` = kind + normalized_key (unique to the item when unkeyed and vectorless),
          ``dedup_key`` = hash of kind + normalized_key + value,
          ``session_key`` = session of the first ChatStorage evidence ref, else the creation date.
          Atoms of another identity can never be read: every query binds the identity triple.
          """

  # memory/unified/manager.py  (modifies; anchors :123, :136 and :1091)
  class UnifiedMemoryManager:
      # __init__ gains: user_embedding_provider: Any | None = None
      consolidator: UserConsolidator | None
      """Built in __init__ when config.enable_user_consolidation and user_memory_store is not None."""

      async def _run_user_consolidation(self, scope: MemoryRequestScope) -> None:
          """Run the consolidator after extraction applied at least one record; never raises (logs the exception type)."""

  # memory/agent_memory/factory.py  (modifies create_memory_manager; anchor :216)
  # When config.user_embedding is set: SharedEpisodeEmbeddingProvider.acquire(config.user_embedding),
  # registered as an owned _ManagedResource and preloaded, exactly as the episodic branch does at :202-204,
  # then passed as user_embedding_provider.
  ```

### Module 9: Brain adapter
- **Path**: `memory/dream/models.py`, `memory/dream/runner.py`
- **Responsibility**: Order-independent clustering in the dream cycle, behind a flag.
- **Depends on**: Module 7
- **Interface Skeleton**:
  ```python
  # memory/dream/models.py  (modifies; anchors :102 and :154)
  class DreamConfig(BaseModel):  # verified: memory/dream/models.py:64
      deterministic_clustering: bool = False
      """When True, cluster by connected components at ``similarity_threshold`` instead of the greedy single pass."""

  class DreamCycleReport(BaseModel):  # verified: memory/dream/models.py:123
      gate_receipts: list[GateReceipt] = Field(default_factory=list)

  # memory/dream/runner.py  (modifies _cluster_by_embedding, verified: memory/dream/runner.py:336)
  # With the flag: groups = connected_components(vectors, similarity_threshold) mapped back to episodes.
  # Without it: the existing loop, byte-for-byte. The category fallback is untouched.
  # run_cycle appends one GateReceipt(stage="cluster", reason="clustered", counts={"items", "clusters"}).
  ```

### Module 10 (Phase 3): Special-category filter
- **Path**: `memory/user/special_categories.py` (new)
- **Responsibility**: Deterministic pre-LLM screen for GDPR art. 9 content.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # memory/user/special_categories.py  (new)
  SPECIAL_CATEGORIES: tuple[str, ...]
  """The eight categories of GDPR art. 9(1): ethnic_origin, political_opinion, religious_belief,
  union_membership, genetic, biometric, health, sex_life_orientation (§8 Q2)."""

  def special_category(text: str) -> str | None:
      """Return the first special category whose closed lexicon (English and Spanish) matches ``text``, else None.

      Case- and accent-insensitive whole-word matching. Deterministic and offline.
      # shortcut: keyword lexicon, misses paraphrase; replace with a classifier when one beats it on the EN/ES samples.
      """
  ```

### Module 11 (Phase 3): Schema ledger
- **Path**: `memory/user/schemas.py` (new), `memory/user/store.py`
- **Responsibility**: Persistence, serving rule and erasure of user schemas.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # memory/user/schemas.py  (new)
  class UserSchema(BaseModel): ...      # §2 Data Models
  class SchemaProposal(BaseModel): ...  # §2 Data Models

  class SchemaStore:
      """User schemas over ``store.transaction()``; identity is bound in every statement."""

      def __init__(self, store: UserMemoryStore, *, min_support: int) -> None: ...

      async def propose(self, schema: UserSchema, *, scope: MemoryRequestScope) -> bool:
          """Insert a ``pending`` schema and its evidence rows; False when the schema_id already exists.

          Raises:
              ValueError: identity mismatch, or an evidence id that is not an active atom of this user.
          """

      async def add_evidence(self, schema_id: str, knowledge_ids: Sequence[str], *, scope: MemoryRequestScope) -> int:
          """Link more active atoms of this user to an existing schema; returns the rows added."""

      async def resolve(self, schema_id: str, *, scope: MemoryRequestScope, confirm: bool, now: datetime) -> bool:
          """Move a ``pending`` schema to ``active`` (stamping confirmed_at) or ``rejected``; False when not pending or unknown."""

      async def served(self, *, scope: MemoryRequestScope, limit: int = 10) -> list[UserSchema]:
          """Return ``active`` schemas whose still-active evidence count is >= min_support, highest support first."""

      async def listing(self, *, scope: MemoryRequestScope, status: str | None = None) -> list[UserSchema]:
          """Return the user's schemas with their current support, for anchors and for the pending list."""

  # memory/user/store.py  (modifies forget, anchor memory/user/store.py:653)
  # Inside the existing transaction, when related_ids is non-empty and before the derivative-forget loop:
  # every schema of this identity citing any related id is deleted with all its evidence rows.
  ```

### Module 12 (Phase 3): Schema induction
- **Path**: `memory/user/consolidation.py`, `memory/unified/manager.py`
- **Responsibility**: The only LLM call of the feature, after every deterministic stage.
- **Depends on**: Modules 8, 10, 11
- **Interface Skeleton**:
  ```python
  # memory/user/consolidation.py  (modifies)
  class UserConsolidator:
      # __init__ gains: schemas: SchemaStore | None = None, max_llm_calls_per_day: int = 20
      # run(): passes SchemaStore.listing() (active and rejected) as anchors; attached items become add_evidence.

      async def induce(
          self, result: GateResult, *, scope: MemoryRequestScope, client: AbstractClient, now: datetime
      ) -> int:
          """Turn each admitted cluster into at most one ``pending`` schema; return how many were stored.

          Per cluster, in order, each stop persisting a receipt:
          1. ``special_category`` over every member's text -> stage ``filter``, reason ``special_category``.
          2. Tenant calls today (``induce`` receipts since UTC midnight) >= budget -> stage ``budget``,
             reason ``daily_budget``; remaining clusters are left for a later run.
          3. One ``client.ask`` (temperature 0, ``use_tools=False``, bounded ``max_tokens``) with a
             closed system prompt; members are passed as delimited data with their ids.
          4. Output parsed into ``SchemaProposal``; rejected with reason ``invalid_output`` unless
             cited_ids are a subset of the cluster, number >= min_support, and the statement passes
             ``special_category``. No retry in the same run.
          5. ``SchemaStore.propose`` with ``schema_id`` derived from the sorted cited ids.
          The model never supplies identity, status or evidence beyond ``cited_ids``.
          """

  # memory/unified/manager.py  (modifies _record_user_knowledge, verified: memory/unified/manager.py:1038)
  class UnifiedMemoryManager:
      @asynccontextmanager
      async def _extraction_client_session(self) -> AsyncIterator[Any]:
          """Yield an entered extraction client and close it on exit.

          The acquisition block now at manager.py:1047-1067, moved unchanged; ``_record_user_knowledge``
          and ``_run_user_consolidation`` both use it.
          """
      # _run_user_consolidation: after run(), when config.enable_user_schemas and the result has
      # admitted clusters, open a client session and call induce().
  ```

### Module 13 (Phase 3): Schema surfaces
- **Path**: `memory/unified/manager.py`, `memory/user/tools.py`
- **Responsibility**: Serve confirmed schemas and let the user resolve pending ones.
- **Depends on**: Modules 5, 6, 11
- **Interface Skeleton**:
  ```python
  # memory/unified/manager.py  (modifies)
  class UnifiedMemoryManager:
      schemas: SchemaStore | None
      """Built in __init__ when config.enable_user_schemas and user_memory_store is not None."""

      async def _get_schema_candidates(self, scope: MemoryRequestScope) -> list[MemoryCandidate]:
          """Return ``SchemaStore.served`` as candidates: source="user_schema", candidate_type="user",
          text ``"<schema_type>: <statement> (evidence: <support>)"``, relevance by support. Failures yield []."""

  # memory/user/tools.py  (modifies)
  class UserMemoryToolkit:
      async def confirm_schema(self, schema_id: str) -> dict[str, Any]:
          """Confirm a pattern noticed about the user. Call only after the user explicitly agreed in this conversation."""

      async def reject_schema(self, schema_id: str) -> dict[str, Any]:
          """Discard a pattern the user does not want remembered; it will not be proposed again."""
      # list_pending_memories also returns pending schemas, each tagged "type": "schema".
  ```

---

## 4. Test Specification

### Unit Tests

Test paths are under `packages/ai-parrot/tests/memory/`.

| Test | Module | Description |
|---|---|---|
| `user/test_store.py::test_schema3_file_migrates_to_4` | M1 | A schema-3 file gains the columns and tables; version row is 4; data preserved |
| `user/test_store.py::test_transaction_rolls_back_on_error` | M1 | An exception inside `transaction()` leaves no partial write |
| `user/test_confirm.py::test_confirm_activates_pending` | M2 | `pending` → `active`, `confirmed_at` set, profile now returns it |
| `user/test_confirm.py::test_confirm_supersedes_same_key_active` | M2 | The previous active record becomes `superseded` |
| `user/test_confirm.py::test_reject_erases_and_blocks_reproposal` | M2 | Row and events gone; the same inferred upsert returns `ignored` |
| `user/test_confirm.py::test_resolve_conflicts_and_replay` | M2 | Stale revision / non-pending → `conflict`; same `event_id` → `duplicate` |
| `user/test_intentions.py::test_create_validates_due_at` | M3 | Naive or past datetime and blank statement raise; valid input is stored in UTC |
| `user/test_intentions.py::test_create_is_idempotent_and_capped` | M3 | Same `event_id` → `duplicate`; over `max_open` → `ignored` |
| `user/test_intentions.py::test_open_horizon_and_isolation` | M3 | Due and upcoming selection; another agent or user sees nothing |
| `user/test_intentions.py::test_reschedule_complete_cancel` | M3 | CAS on revision; rows deleted on complete and cancel |
| `user/test_intentions.py::test_sweep_demotes_to_fact_once` | M3 | Expired row → one explicit `fact`; second sweep is a no-op |
| `user/test_intentions.py::test_sweep_respects_forget_suppression` | M3 | A forgotten demoted fact is not recreated by a replayed sweep |
| `agent_memory/test_config.py::test_derived_flags_require_user_memory` | M4 | Each invalid flag combination raises; mapping copies every key |
| `unified/test_context_sections.py::test_due_intention_is_delivered_without_query_overlap` | M5 | Section present for an unrelated query |
| `unified/test_context_sections.py::test_fixed_sections_respect_total_budget` | M5 | `tokens_used <= max_context_tokens` with all sections full, both `user_priority` values |
| `unified/test_context_sections.py::test_user_derived_candidates_reject_dynamics_state` | M5 | Guard: a `user_intention`/`user_schema` candidate with `dynamics_state_ref` fails validation |
| `user/test_tools.py::test_tools_fail_closed_without_scope` | M6 | No bound scope or no `user_id` → `ValueError` |
| `user/test_tools.py::test_tool_retry_is_duplicate` | M6 | Same call in the same turn returns `duplicate` |
| `user/test_tools.py::test_capability_tools_excluded_when_disabled` | M6 | Tool list follows the three flags |
| `test_gate.py::test_order_independence` | M7 | Shuffled input gives the same `GateResult` |
| `test_gate.py::test_stage_reasons` | M7 | Each stop reason and its counts, with and without vectors |
| `test_gate.py::test_partition_never_mixes` | M7 | Items of different `partition` never share a cluster |
| `test_gate.py::test_attach_and_budget` | M7 | Anchored clusters are attached; overflow is `deferred` deterministically |
| `test_gate.py::test_config_rejects_incoherent_values` | M7 | An int below 1, a threshold outside (0, 1], `link > attach` or `attach > dup` raises `ValueError` |
| `user/test_consolidation.py::test_receipts_persisted_and_run_skipped_when_unchanged` | M8 | One row per stage; second run returns `None` |
| `user/test_consolidation.py::test_receipts_hold_no_content` | M8 | Stored rows contain reason codes and integers only |
| `user/test_consolidation.py::test_embedding_failure_degrades` | M8 | Provider error → vector-less path, no exception |
| `dream/test_runner_gate.py::test_flag_off_keeps_greedy_grouping` | M9 | Default output identical to the current algorithm on an order-sensitive fixture |
| `dream/test_runner_gate.py::test_flag_on_is_order_independent` | M9 | Same groups for permuted episodes; report carries one receipt |
| `dream/test_runner_gate.py::test_dream_package_never_imports_user_derived` | M9 | Guard: no module under `memory/dream` imports `memory.user.schemas` or `memory.user.intentions` |
| `user/test_special_categories.py::test_lexicon_matches_en_es` | M10 | Positive and negative samples per category, accents and case |
| `user/test_schemas.py::test_served_requires_active_and_support` | M11 | Pending, rejected and under-supported schemas are not served |
| `user/test_schemas.py::test_superseded_evidence_drops_support` | M11 | Correcting an evidence atom removes the schema from `served` |
| `user/test_forget.py::test_forget_evidence_deletes_schema` | M11 | Forgetting one evidence atom erases the schema and all its evidence rows, atomically |
| `user/test_schema_induction.py::test_no_llm_without_admitted_cluster` | M12 | Client is never called when the gate admits nothing |
| `user/test_schema_induction.py::test_special_category_cluster_never_reaches_llm` | M12 | Filter receipt written; client not called |
| `user/test_schema_induction.py::test_invalid_output_is_ignored` | M12 | Citations outside the cluster, too few, or flagged statement → no schema, `invalid_output` |
| `user/test_schema_induction.py::test_daily_budget_defers` | M12 | Budget reached → no call, `daily_budget` receipt |
| `user/test_tools.py::test_confirm_schema_then_served` | M13 | A confirmed schema appears in the `user_schemas` section |

### Integration Tests

| Test | Description |
|---|---|
| `unified/test_manager.py::test_intention_round_trip` | Tool create → due in `prepare_context` → complete → absent; real SQLite in `tmp_path` |
| `unified/test_manager.py::test_expired_intention_becomes_fact_in_profile` | After expiry the fact is in `user_knowledge` and the intention section is empty |
| `user/test_intentions.py::test_virtual_week_scenario` | Original data in the style of PM-Bench's "Virtual Week", which is not vendored (§8 Q4). Seven simulated days driven through `IntentionStore` with an explicit `now`; intentions come due, are rescheduled, completed, cancelled and expire. Each day `open(now, horizon)` returns exactly the expected set and every expired intention becomes exactly one `fact` |
| `agent_memory/test_background_extraction.py::test_extraction_unchanged_with_client_session` | The moved client-acquisition block keeps the existing extraction behaviour |
| `user/test_schema_induction.py::test_atoms_to_pending_schema_end_to_end` | Atoms across sessions → gate → fake client → pending schema → confirm → served |

### Validation Contract

tests:
- packages/ai-parrot/tests/memory/test_gate.py
- packages/ai-parrot/tests/memory/user/test_store.py
- packages/ai-parrot/tests/memory/user/test_forget.py
- packages/ai-parrot/tests/memory/user/test_extraction.py
- packages/ai-parrot/tests/memory/user/test_confirm.py
- packages/ai-parrot/tests/memory/user/test_intentions.py
- packages/ai-parrot/tests/memory/user/test_tools.py
- packages/ai-parrot/tests/memory/user/test_consolidation.py
- packages/ai-parrot/tests/memory/unified/test_context.py
- packages/ai-parrot/tests/memory/unified/test_context_sections.py
- packages/ai-parrot/tests/memory/unified/test_manager.py
- packages/ai-parrot/tests/memory/unified/test_mixin.py
- packages/ai-parrot/tests/memory/agent_memory/test_config.py
- packages/ai-parrot/tests/memory/agent_memory/test_config_contract.py
- packages/ai-parrot/tests/memory/agent_memory/test_factory.py
- packages/ai-parrot/tests/memory/agent_memory/test_background_extraction.py
- packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py
- packages/ai-parrot/tests/memory/agent_memory/test_documentation.py
- packages/ai-parrot/tests/memory/dream/test_runner_privacy.py
- packages/ai-parrot/tests/memory/dream/test_eligibility.py
- packages/ai-parrot/tests/memory/dream/test_runner_gate.py
- packages/ai-parrot/tests/memory/dream/test_runner_fairness.py
markers: none

> Phase 3 (M10–M13) is decomposed only after its gate (§8 Q3). That decomposition adds
> `user/test_special_categories.py`, `user/test_schemas.py` and `user/test_schema_induction.py`
> to this contract. They are not operands now, because no Phase 1–2 task creates them.

### Test Data / Fixtures

```python
# Convention of tests/memory/user/: pytest-asyncio functions over a real SQLite file in tmp_path.
@pytest.fixture
async def store(tmp_path):
    async with UserMemoryStore(tmp_path / "memory.sqlite") as opened:
        yield opened            # always closed: an unclosed aiosqlite connection hangs the process

@pytest.fixture
def scope() -> MemoryRequestScope:
    return MemoryRequestScope(tenant_id="t1", agent_id="a1", user_id="u1", session_id="s1",
                              turn_id="turn-1", identity_provenance="server_resolved")

class FakeClient:               # induction and extraction; records calls, returns a canned JSON string
    async def ask(self, prompt, **kwargs): ...
```

---

## 5. Acceptance Criteria

- [ ] AC1 — A schema-3 database opens as schema 4 with its data intact; a schema-4 database opens unchanged.
- [ ] AC2 — `confirm` turns a `pending` record `active` with `confirmed_at` set; it is then delivered by `profile`.
- [ ] AC3 — `reject` erases the record and the same inferred claim is `ignored` when proposed again.
- [ ] AC4 — `confirm`/`reject` on a non-pending record or stale revision return `conflict`; a replayed `event_id` returns `duplicate`.
- [ ] AC5 — `create_intention` refuses a datetime without offset and a past datetime; a valid one is stored in UTC.
- [ ] AC6 — A due intention is in the `pending_intentions` block for a query with no lexical overlap.
- [ ] AC7 — `complete_intention` and `cancel_intention` leave no row; the intention is never delivered again.
- [ ] AC8 — An intention past `expires_at` produces exactly one explicit `fact` carrying its statement and due date, and its row is removed.
- [ ] AC9 — Forgetting that fact does not let a later sweep recreate it.
- [ ] AC10 — With default configuration no new table is written to, no new tool is registered and the assembled context is byte-identical to today's.
- [ ] AC11 — `tokens_used` never exceeds `max_context_tokens` with every section populated.
- [ ] AC12 — Intentions, schemas and receipts of one `(tenant_id, agent_id, user_id)` are never returned for another.
- [ ] AC13 — Every `UserMemoryToolkit` tool raises without a bound request scope with a user; no tool accepts identity arguments.
- [ ] AC14 — `run_gate` returns the same result for any permutation of its input.
- [ ] AC15 — Fewer than `min_new_items` stops at triage with `insufficient_new_evidence`.
- [ ] AC16 — A cluster is admitted only with `min_support` items, `min_sessions` sessions and `min_span_days` days.
- [ ] AC17 — `run_gate` works without vectors (exact dedup, key grouping) and with them (cosine stages).
- [ ] AC18 — Every gate run on the user plane persists one receipt per executed stage; receipts hold only reason codes and integers.
- [ ] AC19 — An unchanged input does not produce a second run.
- [ ] AC20 — Without `user_embedding` no embedding is computed or stored; with it, vectors are stored per atom with the model identity and are erased with the atom.
- [ ] AC21 — With `deterministic_clustering=False` the dream cycle groups exactly as before; with `True` grouping is order-independent.
- [ ] AC22 — `special_category` flags the listed categories in English and Spanish.
- [ ] AC23 — A schema is stored `pending` and is not delivered until confirmed.
- [ ] AC24 — A confirmed schema stops being delivered when its active evidence falls below `min_support`.
- [ ] AC25 — Forgetting any evidence atom deletes the schema and its evidence rows in the same transaction.
- [ ] AC26 — A rejected schema's atoms are not re-proposed as a new schema.
- [ ] AC27 — No induction LLM call happens without an admitted cluster.
- [ ] AC28 — A cluster containing special-category text never reaches the LLM.
- [ ] AC29 — LLM output citing ids outside the cluster, fewer than `min_support` ids, or a flagged statement stores nothing.
- [ ] AC30 — At most `max_schema_llm_calls_per_day` induction calls per tenant per UTC day.
- [ ] AC31 — A confirmed schema is delivered in a `user_schemas` block marked as contextual data.
- [ ] AC32 — Guards: no user-derived candidate can carry a dynamics state; no module under `memory/dream` imports the intention or schema modules.
- [ ] AC33 — `GateConfig` refuses an integer below 1, a threshold outside (0, 1] and any ordering other than `link_threshold <= attach_threshold <= dup_threshold`.
- [ ] AC34 — Over seven simulated days, every day's open intentions match the expected set and every expired intention yields exactly one `fact`.
- [ ] All tests of the Validation Contract pass.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`)
- [ ] No breaking changes to existing public API
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds)

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Paths are relative to `packages/ai-parrot/src/parrot/`. Verified against `origin/dev` `789529a0a9`.

### Verified Imports

```python
from parrot.memory.user.models import UserKnowledge, UserKnowledgeCandidate, UserKnowledgeCommand, UserMemoryReceipt  # memory/user/models.py:71,131,186,220
from parrot.memory.user.store import UserMemoryStore            # memory/user/store.py:118
from parrot.memory.agent_memory.models import AgentMemoryConfig, MemoryRequestScope, ChatStorageEvidenceRef  # memory/agent_memory/models.py:34,89,137
from parrot.memory.agent_memory.runtime import current_memory_scope  # memory/agent_memory/runtime.py:29
from parrot.memory.episodic.local_embedding import EpisodicEmbeddingConfig, SharedEpisodeEmbeddingProvider  # memory/episodic/local_embedding.py:24,80
from parrot.memory.unified.models import MemoryCandidate, MemoryConfig, MemoryContext  # memory/unified/models.py:~20,172,69
from parrot.tools.toolkit import AbstractToolkit                # used at memory/agent_memory/toolkit.py:14
```

`memory/user/__init__.py` exports nothing (docstring only): import from the submodules.

### Existing Class Signatures

```python
# memory/user/models.py
class UserKnowledge(BaseModel):                                  # :71  (extra="forbid")
    knowledge_id: str; tenant_id: str; agent_id: str; user_id: str
    kind: Literal["fact", "preference", "goal", "constraint"]
    normalized_key: str | None; value: Any; context: dict[str, str]
    provenance: Literal["explicit", "inferred"]; evidence_refs: tuple[str, ...]
    status: Literal["active", "pending", "superseded", "invalidated"]
    created_at: datetime; updated_at: datetime; confirmed_at: datetime | None
    valid_from: datetime | None; expires_at: datetime | None
    revision: int; supersedes_id: str | None
class UserKnowledgeCandidate(BaseModel):                         # :131 — evidence_refs must be non-empty
    def initial_status(self) -> Literal["active", "pending"]     # property; explicit -> active
class UserKnowledgeCommand(BaseModel):                           # :186 (frozen, extra="forbid")
    event_id: str; knowledge_id: str | None; expected_revision: int | None
    candidate: UserKnowledgeCandidate | None
    operation: Literal["upsert", "correct", "forget"] = "upsert"  # :195
    evidence_refs: tuple[str, ...] = ()
class UserMemoryReceipt(BaseModel):                              # :220
    knowledge_id: str | None; revision: int | None
    status: Literal["applied", "duplicate", "conflict", "ignored", "storage_unavailable"]

# memory/user/store.py
_ACTIVE_VALID_SELECT = (...)                                     # :33
_SCHEMA_VERSION = 3                                              # :38
_SCHEMA = f"""..."""                                             # :54-101
class UserMemoryStore:                                           # :118
    def __init__(self, path: Path, *, evidence_tenant_resolver: EvidenceTenantResolver | None = None) -> None  # :121
    async def profile(...)                                       # :162
    async def list(self, *, scope: MemoryRequestScope, limit: int = 100) -> list[UserKnowledge]               # :384
    async def upsert(self, command, *, scope) -> UserMemoryReceipt                                             # :417
    async def correct(self, command, *, scope) -> UserMemoryReceipt                                            # :509
    async def forget(self, command, *, scope) -> UserMemoryReceipt                                             # :580
    async def _configure_locked(self) -> aiosqlite.Connection                                                  # :757
    async def _migrate_derivative_forgets(self, database) -> None                                              # :794
    def _require_identity(scope) -> tuple[str, str, str]                                                       # :878 (static)
    def _context_key(context: dict[str, str]) -> str                                                           # :914 (static)
    async def _evidence_available(self, command, scope) -> bool                                                # :975
    async def _suppression(self, database, identity, claim_key) -> str | None                                  # :1024
    async def _event_replay(self, database, identity, event_id, command_payload) -> UserMemoryReceipt | None   # :1061
    async def _record_event(self, database, identity, command, command_payload, receipt) -> None               # :1081
    async def _knowledge_by_id(self, database, identity, knowledge_id) -> UserKnowledge | None                 # :1128
    async def _supersede(self, database, current, now) -> None                                                 # :1217
    async def _rollback(self, database) -> None                                                                # :1230

# memory/agent_memory/models.py
class MemoryRequestScope(BaseModel):                             # :89 (frozen) — tenant_id, agent_id, user_id | None,
    # session_id | None, room_id, crew_id, model_id, execution_id, turn_id, identity_provenance. No timezone.

# memory/unified/models.py
class MemoryCandidate(BaseModel):                                # scope, memory_id, content_version, source, text,
    # relevance, similarity, ranking_score, provenance, candidate_type: Literal["episodic","user","brain","skill"] (:39),
    # dynamics_state_ref, importance, memory_ref, lane (:43). A "user" candidate cannot carry dynamics_state_ref (:61).

# memory/unified/manager.py
class UnifiedMemoryManager:
    def __init__(self, namespace, conversation_memory=None, episodic_store=None, skill_registry=None, config=None,
                 cross_domain_router=None, user_memory_store=None, extraction_client=None, brain_service=None,
                 extraction_client_factory=None) -> None          # :112
    async def prepare_context(self, query: str, *, scope: MemoryRequestScope) -> MemoryContext                  # :230
    async def _get_user_candidates(self, query, scope) -> list[MemoryCandidate]
    async def _record_user_knowledge(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]        # :1038

# memory/unified/context.py
class ContextAssembler:
    def assemble_candidates(self, candidates: list[MemoryCandidate], *, scope: MemoryRequestScope) -> MemoryContext  # :125
    def _estimate_tokens(text: str) -> int                         # :316 (static, len // 4)

# memory/episodic/local_embedding.py
class EpisodicEmbeddingConfig(BaseModel):                        # :24
    def identity(self) -> str                                    # property, :43
class SharedEpisodeEmbeddingProvider(EpisodeEmbeddingProvider):  # :80
    def acquire(cls, config) -> SharedEpisodeEmbeddingProvider   # classmethod, :99
    async def preload(self) -> None                              # :109
    async def embed_batch(self, texts: list[str]) -> list[list[float]]  # :119

# memory/dream/runner.py
class DreamCycleRunner:
    async def _cluster(self, episodes: list[EpisodicMemory]) -> list[list[EpisodicMemory]]                      # :305
    def _cluster_by_embedding(self, episodes, vectors: list[list[float]]) -> list[list[EpisodicMemory]]         # :336

# memory/user/extraction.py
async def extract_user_knowledge(event: MemoryEvent, *, client: AbstractClient, model: str | None = None) -> list[UserKnowledgeCandidate]  # :104
# the call shape to copy: client.ask(text, model=..., max_tokens=1024, temperature=0.0, system_prompt=..., use_tools=False)  # :134
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `IntentionStore`, `SchemaStore`, `UserConsolidator` | `UserMemoryStore` | `transaction()` (M1) | `memory/user/store.py:757` (`_configure_locked`) |
| `IntentionStore.sweep_expired` | `UserMemoryStore.upsert` | method call, outside `transaction()` | `memory/user/store.py:417` |
| `UserMemoryToolkit` | request scope | `current_memory_scope()` | `memory/agent_memory/runtime.py:29` |
| `UserMemoryToolkit` | agent tool manager | `_register_memory_tools` | `memory/agent_memory/mixin.py:202` |
| intention / schema candidates | context | `prepare_context` gather | `memory/unified/manager.py:244-250` |
| `UserConsolidator.run` | background write path | end of `_record_user_knowledge` | `memory/unified/manager.py:1091` |
| `UserConsolidator.induce` | LLM | `AbstractClient.ask` | `memory/user/extraction.py:134` |
| user embedding provider | resource ownership | `_ManagedResource` in `create_memory_manager` | `memory/agent_memory/factory.py:202-204` |
| `connected_components` | dream clustering | `_cluster_by_embedding` | `memory/dream/runner.py:336` |

### Does NOT Exist (Anti-Hallucination)

- ~~`UserMemoryStore.confirm` / `.reject` / `.transaction` / `.resolve_pending`~~ — none exists before this feature (`grep -rn "async def confirm" memory/` → 0).
- ~~`ProspectiveIntention`, `IntentionStore`, `UserSchema`, `SchemaStore`, `UserMemoryToolkit`, `ConsolidationGate`, `GateReceipt`~~ — 0 matches under `memory/`.
- ~~`memory/gate.py`, `memory/user/tools.py`, `memory/user/intentions.py`~~ — files do not exist.
- ~~`MemoryRequestScope.timezone`~~ — no timezone field anywhere in `memory/` (`grep -rn "timezone:" memory/` → 0).
- ~~a `session_id` column or an embedding column on `user_knowledge`~~ — see `_SCHEMA` `:59-74`.
- ~~a special-category / PII classifier in `memory/`~~ — `grep -rni "special_categor" memory/` → 0.
- ~~`UserKnowledge.kind == "intention"`~~ — the Literal has four values and is not extended.
- ~~a job that expires user records~~ — `expires_at` is a read filter only (`_ACTIVE_VALID_SELECT`).
- ~~`AgentMemoryToolkit` request scope~~ — its scope is the configured namespace (`memory/agent_memory/toolkit.py:247`), not `current_memory_scope()`.
- ~~`from parrot.memory.user import …`~~ — the package `__init__` exports nothing.
- ~~`DreamScheduler` as a per-user runner host~~ — typed to `DreamCycleRunner`, exists only with the brain (F007).
- ~~`MemoryWriteReceipt.reason`~~ — no reason field (F008); new reasons live in `GateReceipt`.

### Edit Sites (Blueprint Anchors)

Verified against: `789529a0a9` (`origin/dev`). Paths relative to `packages/ai-parrot/src/parrot/`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `memory/user/store.py` | MODIFY | `_SCHEMA_VERSION = 3` | `store.py:38` | 1 |
| `memory/user/store.py` | MODIFY | `    searchable_text TEXT NOT NULL,` | `store.py:72` | 1 |
| `memory/user/store.py` | MODIFY | `CREATE TABLE IF NOT EXISTS user_derivative_forgets {_DERIVATIVE_FORGETS_COLUMNS};` | `store.py:100` | 1 |
| `memory/user/store.py` | MODIFY | `                await self._migrate_derivative_forgets(database)` | `store.py:777` | 1 |
| `memory/user/store.py` | MODIFY | `    async def derivative_forget_principals(self) -> tuple[ForgetPrincipal, ...]:` | `store.py:674` | 1 |
| `memory/user/store.py` | MODIFY | `                    for episode_id in self._source_episode_ids(evidence_refs):` | `store.py:653` | 1 |
| `memory/user/models.py` | MODIFY | `    operation: Literal["upsert", "correct", "forget"] = "upsert"` | `models.py:195` | 1 |
| `memory/user/models.py` | MODIFY | `            if self.operation == "forget" and self.candidate is not None:` | `models.py:215` | 1 |
| `memory/agent_memory/models.py` | MODIFY | `    max_user_records: int = Field(default=20, ge=0, le=100)` | `models.py:67` | 1 |
| `memory/agent_memory/factory.py` | MODIFY | `        user_priority=config.user_memory_priority,` | `factory.py:120` | 1 |
| `memory/agent_memory/factory.py` | MODIFY | `            user_memory_store = UserMemoryStore(path, **user_options)` | `factory.py:216` | 1 |
| `memory/agent_memory/mixin.py` | MODIFY | `        if self._memory_tool_names or tool_manager is None or getattr(manager, "episodic", None) is None:` | `mixin.py:205` | 1 |
| `memory/unified/models.py` | MODIFY | `    user_knowledge: str = Field(` | `models.py:94` | 1 |
| `memory/unified/models.py` | MODIFY | `        if self.user_knowledge:` | `models.py:163` | 1 |
| `memory/unified/models.py` | MODIFY | `    user_priority: Literal["high", "normal"] = "normal"` | `models.py:217` | 1 |
| `memory/unified/context.py` | MODIFY | `        user_sources = {"user", "user_memory", "user_knowledge"}` | `context.py:158` | 1 |
| `memory/unified/context.py` | MODIFY | `        if self.config.user_priority == "high" and "user_knowledge" in weights:` | `context.py:255` | 1 |
| `memory/unified/context.py` | MODIFY | `        ordered_sections = ("episodic", "skills", "brain", "user_knowledge")` | `context.py:284` | 1 |
| `memory/unified/manager.py` | MODIFY | `        extraction_client_factory: Callable[[], Any] \| None = None,` | `manager.py:123` | 1 |
| `memory/unified/manager.py` | MODIFY | `        self.brain_service = brain_service` | `manager.py:136` | 1 |
| `memory/unified/manager.py` | MODIFY | `        user_task = self._get_user_candidates(query, scope)` | `manager.py:246` | 1 |
| `memory/unified/manager.py` | MODIFY | `    async def _record_user_knowledge(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]:` | `manager.py:1038` | 1 |
| `memory/unified/manager.py` | MODIFY | `        return statuses, knowledge_ids, failures` | `manager.py:1091` | 1 |
| `memory/dream/models.py` | MODIFY | `    heuristic_distill: bool = True` | `models.py:102` | 1 |
| `memory/dream/models.py` | MODIFY | `    groups_rejected_privacy: int = 0` | `models.py:154` | 1 |
| `memory/dream/runner.py` | MODIFY | `        centroids: list[list[float]] = []` | `runner.py:353` | 1 |
| `memory/dream/runner.py` | MODIFY | `            groups = await self._cluster(episodes)` | `runner.py:142` | 1 |
| `memory/gate.py` | CREATE | — | — | — |
| `memory/user/intentions.py` | CREATE | — | — | — |
| `memory/user/tools.py` | CREATE | — | — | — |
| `memory/user/consolidation.py` | CREATE | — | — | — |
| `memory/user/special_categories.py` | CREATE | — | — | — |
| `memory/user/schemas.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Mutations: `BEGIN IMMEDIATE`, idempotent replay by `event_id`, receipt statuses of `UserMemoryReceipt` (`store.py:417-507`).
- Inline DDL with a hand-written, idempotent migration called from `_configure_locked` (`store.py:777`, `:794`).
- Identity first: every SQL statement binds `tenant_id`, `agent_id`, `user_id` from `_require_identity(scope)`; no method accepts identity from a payload.
- Erasure is physical (`PRAGMA secure_delete=ON` is already set) and resurrection goes through the suppression check of `upsert` (`store.py:456-467`).
- Tools: one `AbstractToolkit` per store, request scope from `current_memory_scope()`, as `EpisodicMemoryToolkit` (`episodic/tools.py:22`). Each tool docstring is the LLM-facing description and states the boundary with `ReminderToolkit`.
- Retrieval failures never fail a request: log the exception type and return `[]` (`manager.py`, `_get_user_candidates`).
- LLM output is data: parse into a Pydantic model with `extra="forbid"`, drop on any validation error, never trust identity or status from it (`user/extraction.py:104-154`).
- Tests: `pytest-asyncio` functions over a real SQLite file in `tmp_path`; always close the store.
- Wiki pages: titles without hyphens, feature ids written `(FEAT 942)`.

### Known Risks / Gotchas

- **`store.py` is young and shared** (18 commits in three weeks; the derivative-forget code is days old). M1, M2 and M11 edit it and are serialized; each adds its own regression tests.
- **The store lock is not re-entrant.** `sweep_expired` calls `upsert` outside `transaction()`; calling a public store method inside the block deadlocks.
- **Chat-storage evidence is session-bound** (`_evidence_available`, `store.py:988-993`). Intentions therefore carry only `event:` refs; a demotion in a later session with a `chatstorage/` ref would be `ignored`.
- **Confirmation is mediated by the model.** Code cannot verify that the user agreed before `confirm_memory`/`confirm_schema` is called; the tool descriptions say so and the rule is listed in the wiki. Rejection is always available.
- **`explicit`/`inferred` is assigned by extraction heuristics** (F018); schema gating over `active` atoms inherits that weakness.
- **Schema value is unproven** (proposal C12): 4–5 active atoms observed after a session against a default of 3 atoms, 2 sessions, 7 days. The Phase 3 gate above exists for this reason.
- **The guiding example ("tables on Mondays") needs temporal co-occurrence** that atoms do not record; `session_key` and `observed_at` give support and span only. Not solved here.
- **Embeddings of user atoms amend a FEAT-904 non-goal** (proposal U4): opt-in, used only by the gate, never for recall, erased with the row.
- **`memory/dream/runner.py` belongs to FEAT-889**, whose Phase 2 will edit it (proposal U5). The M9 change is one flag-guarded branch; whoever decomposes FEAT-889 Phase 2 rebases over it. FEAT-944 (`dream-runner-fixes`) is also open on `run_cycle` in the same file and goes first.
- **Two reminder-like tools** on agents that also load `ReminderToolkit`; the model may choose inconsistently.
- **No multi-host lease on the user plane.** Sweep and consolidation are idempotent in SQL instead.
- **Thresholds are uncalibrated** (`dup_threshold` 0.92 was never confirmed in the literature review). The §2 defaults are provisional v1 values (§8 Q1); receipts are the calibration data, and recalibrating is a follow-up that blocks nothing.
- **The client-session extraction in M12 moves shipped code.** `test_background_extraction.py` is in the Validation Contract for that reason.

### External Dependencies

None. `aiosqlite` (`packages/ai-parrot/pyproject.toml:209`) and `pydantic` (`:54`) are already declared;
`sentence-transformers` is reached only through the existing `SharedEpisodeEmbeddingProvider`.
No `numpy`, `scikit-learn`, `hdbscan` or `datasketch`.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | Expiry is swept lazily at context preparation | A user who never returns keeps unswept rows | Retention must be enforced without a visit — host the sweep in `InProcessScheduler` |
| M3 | Terminal intentions are deleted, not kept as history | No audit of why an intention left the context | An audit requirement appears |
| M5/M13 | Schemas precede their member atoms; members are still delivered | Duplicated tokens inside the 2000-token budget | Token pressure is measured |
| M7 | O(n²) pairwise cosine in pure Python | Fine for hundreds of atoms per user | A user plane or dream cycle exceeds ~2000 items per run |
| M8 | `session_key` falls back to the creation date | Under-counts sessions on the same day | Evidence carries a session for every atom |
| M9 | Brain receipts live in the logged report only | Not queryable | Brain clustering needs calibration |
| M10 | Keyword lexicon (EN/ES) | Misses paraphrase and other languages | A classifier beats the lexicon on the EN/ES samples, or a deployment needs another language |

---

## Decisions

```yaml
schema_version: 1
document_id: memory-overlay
entries:
  - id: user-derived-records-stay-in-user-plane
    statement: Intentions, user schemas and gate receipts are tables of the user-memory SQLite plane keyed by tenant, agent and user; no new memory subsystem, backend or bitemporal profile plane is introduced.
    relation: constrains
    about: [memory]
    targets: ["file:packages/ai-parrot/src/parrot/memory/user/store.py"]
    contradicts: []
    supersedes: []
    rationale: FEAT-571 and FEAT-892 exclude a fourth memory subsystem and a bitemporal profile plane; staying inside the user plane keeps forget atomic in one transaction.
    rejected_alternatives: ["graph store on ArangoDB", "external engine behind an adapter", "bitemporal schema rows"]
  - id: inferred-user-records-need-confirmation
    statement: An inferred user record or an induced schema is served only after an explicit confirm operation; nothing inferred becomes active on its own.
    relation: requires
    about: [memory]
    targets: ["file:packages/ai-parrot/src/parrot/memory/user/models.py"]
    contradicts: []
    supersedes: []
    rationale: Provenance and confirmation are the contract that separates ai-parrot from LLM-governed memory engines.
    rejected_alternatives: ["auto-activation after N observations", "unconfirmed suggestions in context"]
  - id: no-consolidation-llm-without-admitted-cluster
    statement: A consolidation LLM call over user atoms happens only for a cluster admitted by the deterministic gate that also passed the special-category filter and the daily budget.
    relation: requires
    about: [memory]
    targets: ["file:packages/ai-parrot/src/parrot/memory/unified/manager.py"]
    contradicts: []
    supersedes: []
    rationale: Cost and privacy must be decided in code and be auditable from receipts.
    rejected_alternatives: ["LLM-decided admission", "trained memory writer"]
  - id: user-atom-embeddings-are-gate-only
    statement: User-knowledge embeddings exist only when user_embedding is configured, are used only by the consolidation gate and never for recall.
    relation: constrains
    about: [memory]
    targets: ["file:packages/ai-parrot/src/parrot/memory/agent_memory/factory.py"]
    contradicts: []
    supersedes: []
    rationale: Amends the FEAT-904 non-goal on user-knowledge embeddings narrowly (proposal U4) while keeping lexical recall.
    rejected_alternatives: ["embedding-free gate only", "semantic recall of user knowledge"]
  - id: dream-clustering-change-is-flagged
    statement: Deterministic clustering in the dream cycle is selected by DreamConfig.deterministic_clustering, default False; no other dream behaviour changes in this feature.
    relation: constrains
    about: [memory]
    targets: ["file:packages/ai-parrot/src/parrot/memory/dream/runner.py"]
    contradicts: []
    supersedes: []
    rationale: memory/dream is owned by FEAT-889, whose Phase 2 edits the same file (proposal U5).
    rejected_alternatives: ["replace the greedy clustering outright", "defer the brain side to FEAT-889 Phase 2"]
  - id: forgetting-evidence-erases-derived-schemas
    statement: Forgetting a user record deletes, in the same transaction, every schema that cites it.
    relation: requires
    about: [memory]
    targets: ["file:packages/ai-parrot/src/parrot/memory/user/store.py"]
    contradicts: []
    supersedes: []
    rationale: An LLM-written statement may restate the forgotten content; erasure must cover lineage (GDPR art. 17).
    rejected_alternatives: ["recompute support and keep the statement", "asynchronous cascade queue"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:9c7fd6eae2b319505f10bd75584cb8adbd62fc57594534d88a49950424065f8b evaluation_digest=sha256:d16eba78ae7e61790e63b14aec54d4aa98d897806dcd2b5658c888d95e57bb83 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:memory-overlay#forgetting-evidence-erases-derived-schemas@1, adr:spec:memory-overlay#user-derived-records-stay-in-user-plane@1; scope: file:packages/ai-parrot/src/parrot/memory/user/store.py; message: adr:spec:memory-overlay#forgetting-evidence-erases-derived-schemas and adr:spec:memory-overlay#user-derived-records-stay-in-user-plane share targets and about without an explicit link

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: consolidation-gate, privacy, prospective-memory, user-memory
- Targets resolved: 5/5
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 5,
    "targets_total": 5,
    "unmapped_tags": [
      "consolidation-gate",
      "privacy",
      "prospective-memory",
      "user-memory"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:d16eba78ae7e61790e63b14aec54d4aa98d897806dcd2b5658c888d95e57bb83",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:e09515bb65a0b0529cb4047fa1a4f1f035f52f2cc2dfeae05ccb1a44009a7bb5",
      "kind": "possible-supersession",
      "message": "adr:spec:memory-overlay#forgetting-evidence-erases-derived-schemas and adr:spec:memory-overlay#user-derived-records-stay-in-user-plane share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:memory-overlay#forgetting-evidence-erases-derived-schemas",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:memory-overlay#user-derived-records-stay-in-user-plane",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot/src/parrot/memory/user/store.py"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:9c7fd6eae2b319505f10bd75584cb8adbd62fc57594534d88a49950424065f8b",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:c11dc084a4d0980f132cf3193bf43f38d4bd9bc504bd4856cb592b7c764f97ad",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

Resolved in the proposal — carried forward verbatim:

- [x] U1 — How much does FEAT-942 cover? — *Resolved in proposal*: the three pieces in one phased spec: confirmation + intentions, then the gate, then the Schema Ledger. → Phases in §3.
- [x] U2 — Relation to `ReminderToolkit`? — *Resolved in proposal*: they coexist. Reminder = out-of-turn push; intention = context on the next relevant turn. No code link. → Non-Goals, M6 tool descriptions.
- [x] U3 — Source of the timezone? — *Resolved in proposal*: absolute datetime. The tool requires ISO with offset, the model resolves the relative expression and code only validates. No contract change. → M3 `create`, M6 `create_intention`, AC5.
- [x] U4 — Gate with or without embeddings? — *Resolved in proposal*: opt-in cosine from the start, reusing the episodic MiniLM worker; embedding column and migration for user atoms. → M1 columns, M4 `user_embedding`, M8, AC20.
- [x] U5 — Where does the brain side of the gate go? — *Resolved in proposal*: inside FEAT-942, modifying `runner.py` behind a flag whose default keeps current behaviour. → M9, AC21.

Decided while writing this spec (each is a default the owner can overturn before approval):

- [x] R1 — Does demotion create `kind=fact` or a new kind? — *Resolved in spec*: `kind="fact"` with value `{"past_intention", "due_at"}`. A new kind would widen a persisted Literal that extraction, ranking and tests enumerate.
- [x] R2 — Host of expiry? — *Resolved in spec*: lazy sweep in `prepare_context`. No scheduler exists on the user plane without the brain; the limit is in §7 Known Shortcuts.
- [x] R3 — `schema_type` and forbidden categories in code or configurable? — *Resolved in spec*: closed sets in code (`SchemaType`, `SPECIAL_CATEGORIES`). No criterion needs configuration.
- [x] R4 — Do terminal intentions keep a row? — *Resolved in spec*: no; complete, cancel and expiry delete the row (data minimisation). This drops the `fulfilled`/`canceled`/`expired` states the proposal listed; `due` is derived.
- [x] R5 — Does a schema replace its member atoms in context? — *Resolved in spec*: it precedes them; dropping explicit atoms when a schema misses the budget would lose user constraints.
- [x] R6 — Which toolkit hosts the agent tools? — *Resolved in spec*: a new request-scoped `UserMemoryToolkit`, not `AgentMemoryToolkit` as the proposal assumed; the latter derives scope from a static namespace (`toolkit.py:247`) and cannot act for the requesting user.

Resolved by the owner on 2026-12-03:

- [x] Q1 — Initial values of `min_support`/`min_sessions`/`min_span_days` and of the three cosine thresholds? — *Resolved*: the current defaults ship as provisional v1 values (k=3, s=2, d=7 days; `dup` 0.92, `link` 0.75, `attach` 0.80) and stay tunable per agent through `user_consolidation`. They are conservative on purpose: with 4–5 active atoms per session (F027), most users stay below the gate for a while. `GateConfig` gains a validator: every int >= 1, every threshold in (0, 1], `link <= attach <= dup`. Recalibrating from receipts is a follow-up and blocks nothing. → §2 `GateConfig`, M7, AC33.
- [x] Q2 — Special-category lexicon, legal basis, transparency text, and whether a confirmed schema is "profiling" (GDPR art. 4(4), 13, 22)? — *Resolved*: these belong to the controller that deploys ai-parrot, not to the framework. The framework supplies the mechanisms: every capability off by default, the art. 9 pre-LLM filter, explicit confirmation, the erasure cascade and receipts without content. `SPECIAL_CATEGORIES` is fixed in code as the eight categories of art. 9(1). The EN/ES lexicon terms are chosen and tested in the M10 task. As a conservative assumption, the documentation treats a confirmed schema as profiling under art. 4(4). Schemas are used only as context; no decision with legal or similarly significant effect is taken from them. `wiki/memory/consolidation-gate.md` carries a deployer checklist: legal basis, transparency text, the right to object and to erasure, and the limits of the lexicon. The DPO no longer owns this question. → Non-Goals, M10, §10.
- [x] Q3 — Waive the Phase 3 gate (receipts showing admitted clusters) or keep it? — *Resolved*: kept, with an exit criterion. If eight weeks of receipts from a deployment with `enable_user_consolidation` on show no `admitted` cluster, Phase 3 (M10–M13) is re-scoped or dropped, not waived. → Header "Phase gates".
- [x] Q4 — Adopt PM-Bench as a regression suite for intentions? — *Resolved*: no. On 2026-12-03 the GitHub API returned `license: null` for `genglinliu/PMBench`, and its README names no licence, so neither its code nor its data can be vendored. PM-Bench also measures the LLM's decision to act on a deferred task, while this design keeps the clock and the triggers in code, so a CI run would depend on the LLM. Instead an original, deterministic "Virtual Week" scenario is added. → §4 `test_virtual_week_scenario`, AC34.

Unresolved: none.

---

## 9. Design Research Cross-Check

> Status: skipped (exploration document status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/memory/user-memory.md` — update: confirm/reject, schema version 4, forget cascade, agent-facing tools
  - `wiki/memory/prospective-intentions.md` — create: lifecycle, tool contract, boundary with `ReminderToolkit`, expiry and demotion
  - `wiki/memory/consolidation-gate.md` — create: stages, reason codes, receipts, embeddings opt-in, Schema Ledger and privacy rules, provisional threshold defaults, and a deployer privacy checklist (legal basis, transparency text, profiling assumption, right to object and to erasure, lexicon limits; §8 Q2)
  - `wiki/memory/dream-cycle.md` — update: `deterministic_clustering` flag and the amendment over FEAT-889
  - `wiki/memory/agent-memory.md` — update: new configuration keys and their dependencies
- **API modules**:
  - `parrot.memory.gate`
  - `parrot.memory.user.intentions`
  - `parrot.memory.user.tools`
  - `parrot.memory.user.consolidation`
  - `parrot.memory.user.schemas`

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph** (an edge means "imports a symbol of"):
  - M3 → M1 (`UserMemoryStore.transaction`, `user_intentions`)
  - M4 → M7 (`GateConfig`)
  - M5 → M3 (`IntentionStore.open`), M5 → M4 (config keys)
  - M6 → M2 (`resolve_pending`), M6 → M3, M6 → M4
  - M8 → M1, M8 → M4, M8 → M7
  - M9 → M7 (`connected_components`, `GateReceipt`)
  - M11 → M1
  - M12 → M8, M12 → M10, M12 → M11
  - M13 → M5, M13 → M6, M13 → M11
  - M1, M2, M7 and M10 have no edge between them and run concurrently.
- **Shared files** (their tasks are serialized):
  - `memory/user/store.py`: M1, M2, M11
  - `memory/unified/manager.py`: M5, M8, M12, M13
  - `memory/unified/models.py`: M4, M5
  - `memory/agent_memory/factory.py`: M4, M8
  - `memory/user/tools.py`: M6, M13
  - `memory/user/consolidation.py`: M8, M12
- **Exclusive resources**: none (the schema migration is in-code; no lockfile or extension rebuild).
- **Cross-feature dependencies**: FEAT-944 (`dream-runner-fixes`, tasks created 2026-12-03, not yet implemented) modifies `run_cycle` in `memory/dream/runner.py`; M9 lands after it, and `/sdd-task` re-verifies the two `runner.py` anchors against the tree that contains it. FEAT-889 Phase 2 (not yet decomposed) edits the same file and rebases over M9. Nothing else must merge first.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Jesus Lara, with Claude | Initial draft from the FEAT-942 proposal |
| 0.2 | 2026-12-03 | Jesus Lara, with Claude | Open questions Q1–Q4 resolved: provisional threshold defaults plus a `GateConfig` validator, privacy obligations assigned to the deployer, Phase 3 gate kept with an exit criterion, PM-Bench not adopted and replaced by an original Virtual Week scenario |
