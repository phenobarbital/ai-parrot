---
id: F002
query_id: Q021
type: read
intent: "UserMemoryStore: backend (SQLite?), DDL/migrations, upsert/correct/forget, derivative forget, confirmation flow, expiry handling."
executed_at: 2026-12-03T02:01:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-002, FC-005, FC-010, FC-014, FW-006]
---

# F002 — UserMemoryStore: aiosqlite only, inline DDL, hand-rolled schema version 3

## Summary

[FC-002] Source claim PARTLY TRUE: the user store is SQLite-only (`aiosqlite`, WAL, `secure_delete=ON`); there is no
pgvector backend for user memory, so "SQLite/pgvector" in Option A applies only to SQLite here. DDL is one
inline `_SCHEMA` script with four tables (`user_knowledge`, `user_knowledge_events`,
`user_knowledge_suppressions`, `user_derivative_forgets`) plus `user_memory_schema(component, version)`.
Migration is a hand-written step (`_migrate_derivative_forgets`) inside `_configure_locked`; a newer on-disk
version raises. Rows store the full Pydantic record as a JSON `payload` column; only scope, kind, key, status
and validity are real columns. Every mutation is `BEGIN IMMEDIATE` + idempotent replay by `event_id`.
Recall is lexical only (`query_terms` + `searchable_text`): the user plane has NO embeddings.

[FC-005] Source claim CONFIRMED: `MAX_CANDIDATES = 8` per turn, one `client.ask` call with a JSON-array contract.
Two facts the source does not state and that constrain intentions: (1) `explicit` is granted ONLY when the
string value appears verbatim in the user text (`_cap_provenance`); a structured value (dict with trigger
fields) can never be verified and is always `inferred` → `pending`. So "recuérdame revisar el contrato el
viernes" extracted as a structured intention would be born `inferred` under today's rule. (2) The prompt
explicitly tells the model that "a request or instruction for the current task ... is not user knowledge" —
reminders are currently filtered OUT by design. Adding `kind=intention` needs a prompt change, a new
candidate model (the Literal forbids it, `extra="forbid"`), and a provenance rule for structured triggers.
Extraction runs detached in the background after the response, so the agent cannot confirm registration in
the same turn from this path.

[FC-010] `AgentMemoryMixin.prepare_memory` delegates to `UnifiedMemoryManager.prepare_context`, which gathers four
candidate lists concurrently (episodic, skills, user, brain) and packs them in `ContextAssembler.
assemble_candidates`. Sections are a HARD-CODED dict (`episodic`, `skills`, `brain`, `user_knowledge`) with a
`candidate_type → section` map; a candidate is included whole or omitted; a candidate whose `scope` is not
equal to the request scope is dropped. User knowledge is served via `UserMemoryStore.profile` (lexical rank,
`limit=user_max_records`) and rendered as `"<kind>: <json value>"`. With `user_priority == "high"` the user
section is packed first under its own cap. New `pending_intentions` / `user_schemas` blocks therefore need:
new `MemoryCandidate.candidate_type` values (or reuse of `"user"` with a distinct `source`), new section keys
and weights, new fields on `MemoryContext`, and new `_get_*_candidates` tasks. Note `prepare_context` is
query-driven; a `due` intention must be injected regardless of lexical overlap with the query, which the
current profile ranking does not do.

[FC-014] Four things the proposal assumes or needs do NOT exist in `packages/ai-parrot/src/parrot/memory/`:
(1) No special-category (art. 9) / sensitive / PII classifier: grep
`special.categor|sensitive|prohibit|forbidden_categor|\bpii\b` returns zero hits. The only privacy filters
are the dream distill prompt's `personal_data` flag and `redact_text` (FC-006). "Categorías prohibidas se
descartan antes del LLM" requires a new deterministic classifier with no precedent here.
(2) No user timezone: grep `ZoneInfo|timezone_name|user_timezone` returns zero hits; every `tzinfo` hit only
normalises to UTC. Trigger validation "en la zona horaria del scope" has no source of truth.
(3) No embeddings on user knowledge: `memory/user/*.py` never embeds; recall is lexical. Gate stages
"coseno ≥ τ_dup / τ_link / τ_attach" over atoms need a new embedding step and storage.
(4) No `session_id` or `created_at` column on `user_knowledge`: "≥s sesiones, ≥d días" support must be
derived by parsing `evidence_refs` (chatstorage refs carry the session; `event:` refs do not) and from the
JSON payload's `created_at`.

[FW-006] `AgentMemoryMixin.prepare_memory` (mixin.py L83-103) only delegates to `manager.prepare_context(query, scope=scope)` and returns a `MemoryContext`; `complete_memory` (L105-127) returns `None` (no receipt to the caller) and, for `kind == "response"` with an extraction client, runs `_record_in_background` as an owned asyncio task. So (a) the source's new `pending_intentions` / `user_schemas` blocks belong in `UnifiedMemoryManager.prepare_context` + the context assembler, not in the mixin; (b) "el agente confirma el registro" in the same turn cannot rely on `complete_memory` — the write happens after the answer, in the background. `AgentMemoryConfig` has four per-source budgets (`episodic/user/brain/skills_context_tokens`), `max_context_tokens=2000` with 10% headroom, `user_memory_priority`, and flags `enable_episodic_memory`, `enable_user_memory`, `enable_brain`, `memory_dynamics`; no schema/intention flags or budgets exist.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 38-38
  symbol: `_SCHEMA_VERSION`
  excerpt: |
    _SCHEMA_VERSION = 3

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 54-101
  symbol: `_SCHEMA`
  excerpt: |
    CREATE TABLE IF NOT EXISTS user_memory_schema (component TEXT PRIMARY KEY, version INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS user_knowledge (
        knowledge_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
        kind TEXT NOT NULL, normalized_key TEXT, context_key TEXT NOT NULL, provenance TEXT NOT NULL,
        status TEXT NOT NULL, updated_at TEXT NOT NULL, valid_from TEXT, expires_at TEXT,
        searchable_text TEXT NOT NULL, payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS user_knowledge_events (... PRIMARY KEY (tenant_id, agent_id, user_id, event_id));
    CREATE TABLE IF NOT EXISTS user_knowledge_suppressions (... PRIMARY KEY (tenant_id, agent_id, user_id, claim_key));

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 33-37
  symbol: `_ACTIVE_VALID_SELECT`
  excerpt: |
    "SELECT knowledge_id, payload, searchable_text FROM user_knowledge "
    "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND status = 'active' "
    "AND (valid_from IS NULL OR valid_from <= ?) AND (expires_at IS NULL OR expires_at > ?)"

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 757-792
  symbol: `UserMemoryStore._configure_locked`
  excerpt: |
    database = await aiosqlite.connect(str(self.path), isolation_level=None, timeout=5.0)
    await database.execute("PRAGMA journal_mode=WAL")
    await database.execute("PRAGMA secure_delete=ON")
    await database.executescript(_SCHEMA)
    if row is not None and int(row[0]) > _SCHEMA_VERSION:
        raise ValueError(f"unsupported user memory schema version: {row[0]}")
    await database.execute("BEGIN IMMEDIATE")
    await self._migrate_derivative_forgets(database)

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 417-507
  symbol: `UserMemoryStore.upsert`
  excerpt: |
    await database.execute("BEGIN IMMEDIATE")
    replay = await self._event_replay(database, identity, command.event_id, command_payload)
    if not await self._evidence_available(command, scope):
        receipt = UserMemoryReceipt(status="ignored")
    suppression = await self._suppression(database, identity, self._candidate_claim_key(candidate))

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 162-227
  symbol: `UserMemoryStore.profile`
  excerpt: |
    terms = query_terms(normalized_query)
    return await self._scan_ranked(identity, terms, limit, self._insert_profile_winner)

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 384-415
  symbol: `UserMemoryStore.list`
  excerpt: |
    """List authorized facts with their status and provenance."""
    "SELECT payload FROM user_knowledge WHERE tenant_id = ? AND agent_id = ? AND user_id = ? "
    "ORDER BY updated_at DESC, knowledge_id DESC LIMIT ?"

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/factory.py`
  lines: 196-216
  symbol: `create_memory_manager`
  excerpt: |
    user_memory_store: UserMemoryStore | None = None
    user_memory_store = UserMemoryStore(path, **user_options)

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

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 83-103
  symbol: `AgentMemoryMixin.prepare_memory`
  excerpt: |
    manager = self._memory_manager
    if manager is None:
        ...
        return MemoryContext(tokens_budget=budget)
    self._bind_skill_registry(manager)
    return await manager.prepare_context(query, scope=scope)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 230-258
  symbol: `UnifiedMemoryManager.prepare_context`
  excerpt: |
    episodic_task = self._get_episodic_candidates(query, scope)
    skills_task = self._get_skill_candidates(query, scope)
    user_task = self._get_user_candidates(query, scope)
    brain_task = self._get_brain_candidates(query, scope)
    candidate_groups = await asyncio.gather(episodic_task, skills_task, user_task, brain_task)
    context = self._assembler.assemble_candidates(candidates, scope=scope)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 984-1000
  symbol: `UnifiedMemoryManager._get_user_candidates`
  excerpt: |
    if not self.config.enable_user_memory or self.user_memory_store is None or scope.user_id is None:
        return []
    knowledge = await self.user_memory_store.profile(scope=scope, query=query[:MAX_QUERY_CHARS],
        limit=self.config.user_max_records)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 1202-1213
  symbol: `UnifiedMemoryManager._user_candidate`
  excerpt: |
    return MemoryCandidate(scope=scope, memory_id=knowledge.knowledge_id,
        content_version=str(knowledge.revision), source="user_memory",
        text=f"{knowledge.kind}: {value}", relevance=relevance, candidate_type="user")

- path: `packages/ai-parrot/src/parrot/memory/unified/context.py`
  lines: 125-170
  symbol: `ContextAssembler.assemble_candidates`
  excerpt: |
    section_candidates: dict[str, list[MemoryCandidate]] = {"episodic": [], "skills": [], "brain": [], "user_knowledge": []}
    section_for_type = {"episodic": "episodic", "skill": "skills", "brain": "brain", "user": "user_knowledge"}
    for candidate in candidates:
        if candidate.scope != scope or not candidate.text:
            continue
        if section == "user_knowledge" and scope.user_id is None:
            continue

- path: `packages/ai-parrot/src/parrot/memory/unified/context.py`
  lines: 255-286
  symbol: `ContextAssembler.assemble_candidates`
  excerpt: |
    if self.config.user_priority == "high" and "user_knowledge" in weights:
        user_cap = self.config.user_context_tokens
        if user_cap is None:
            user_cap = int(budget * weights["user_knowledge"])
        user_budget = min(user_cap, budget)
    ...
    ordered_sections = ("episodic", "skills", "brain", "user_knowledge")

- path: `packages/ai-parrot/src/parrot/memory/unified/models.py`
  lines: 172-254
  symbol: `MemoryConfig`
  excerpt: |
    user_max_records: int = Field(default=20, ge=0, le=100)
    user_context_tokens: int | None = Field(default=None, ge=0)
    user_priority: Literal["high", "normal"] = "normal"
    brain_weight: float = Field(default=0.20, ...)
    user_weight: float = Field(default=0.20, ...)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 323-369
  symbol: `UnifiedMemoryManager.record_event`
  excerpt: |
    if event.kind == "tool":
        return await self._record_tool_event(event)
    if event.kind in {"response", "user_knowledge"}:
        user_statuses, user_ids, user_failures = await self._record_user_knowledge(event)

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 59-74
  symbol: `_SCHEMA`
  excerpt: |
    CREATE TABLE IF NOT EXISTS user_knowledge (
        knowledge_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
        kind TEXT NOT NULL, normalized_key TEXT, context_key TEXT NOT NULL, provenance TEXT NOT NULL,
        status TEXT NOT NULL, updated_at TEXT NOT NULL, valid_from TEXT, expires_at TEXT,
        searchable_text TEXT NOT NULL, payload TEXT NOT NULL);

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 23-23
  symbol: `query_terms`
  excerpt: |
    from parrot.memory.lexical import query_terms

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 61-68
  symbol: `_utc_exact`
  excerpt: |
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("timestamps must be aware UTC datetimes")

- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  lines: 132-132
  symbol: `extract_user_knowledge`
  excerpt: |
    evidence = event.evidence_refs or (f"event:{event.event_id}",)

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 15-15
  symbol: `redact_text`
  excerpt: |
    from parrot.security.redaction import redact_text

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 83-103
  symbol: `AgentMemoryMixin.prepare_memory`
  excerpt: |
    async def prepare_memory(self, query: str, *, scope: MemoryRequestScope) -> MemoryContext:
        manager = self._memory_manager
        if manager is None:
            ...
            return MemoryContext(tokens_budget=budget)
        self._bind_skill_registry(manager)
        return await manager.prepare_context(query, scope=scope)

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 105-127
  symbol: `AgentMemoryMixin.complete_memory`
  excerpt: |
    async def complete_memory(self, event: MemoryEvent) -> None:
        ...
        if event.kind == "response" and (... extraction_client_factory ... or ... extraction_client ...):
            # User extraction is a full provider round trip; it must not delay the answer. The task is
            # owned here and drained by cleanup()/_release_memory_resources().
            task = asyncio.ensure_future(self._record_in_background(manager, event))
            ...
            return
        await manager.record_event(event)

- path: `wiki/memory/agent-memory.md`
  lines: 47-67
  symbol: `AgentMemoryConfig`
  excerpt: |
    | `enable_user_memory` | `bool` | `False` | Enable user knowledge storage and retrieval |
    | `enable_brain` | `bool` | `False` | Enable BrainService integration (requires `enable_episodic_memory` ...) |
    | `max_context_tokens` | `int` | `2000` | Maximum tokens for memory context (ge=0) |
    | `user_context_tokens` | `int` | `600` | Relative allocation and hard token ceiling for user knowledge |
    | `user_memory_priority` | `Literal["high", "normal"]` | `"high"` | Priority for user memory in context |
    | `max_user_records` | `int` | `20` | Maximum profile result count (`0..100`) |

- path: `wiki/memory/agent-memory.md`
  lines: 97-108
  symbol: `packing`
  excerpt: |
    The shared generation budget is `int(max_context_tokens * 0.9)`, preserving 10% headroom. In `high` user-memory
    priority, the `user_context_tokens` ceiling is reserved first within that effective budget.
    The four per-source `*_context_tokens` values determine relative weights normalized across enabled sections.

- path: `wiki/memory/agent-memory.md`
  lines: 120-134
  symbol: `background-extraction`
  excerpt: |
    Completed response writes that extract user knowledge run as owned background tasks. ...
    Each extraction gets a fresh client constructed from the host's resolved LLM configuration ...
    Without that factory, automatic extraction is unavailable; episodic recording continues.
    ... Missing resolvers and tenant mismatches reject the knowledge write.

- path: `wiki/memory/agent-memory.md`
  lines: 31-33
  symbol: `AgentMemoryToolkit`
  excerpt: |
    - [`AgentMemoryToolkit`](ref:parrot.memory.agent_memory.toolkit) — Exposes scoped memory operations

## Notes

[FC-002] The store shares one SQLite file (`AgentMemoryConfig.storage_path`) with the episodic SQLite backend, each
plane owning its own tables — so new `user_schema*` / `intention*` tables can live in the same file and
join `user_knowledge` in one transaction. Schema bump would be 3 → 4. `asyncdb` is NOT used here (direct
`aiosqlite`), contrary to the repo's "reuse asyncdb" convention — an existing, deliberate exception.

[FC-005] `valid_from`/`expires_at` in candidates are converted to UTC from any aware datetime the model emits; there
is no user timezone anywhere to resolve "el viernes" (see FC-014).

[FC-010] `context.py` lines 200-390 were only partially read (packing helpers); `MemoryContext` / `MemoryCandidate`
field lists in `unified/models.py` were not read in full — verify their Literals before adding types.
`commit_memory_exposure` states user facts carry no dynamics attribution (see FC-012).

[FC-014] Absence claims — candidates for `absent` probe checks: pattern `ZoneInfo` and pattern `special.categor` under
`packages/ai-parrot/src/parrot/memory`. When evidence is only `event:<id>`, the session is recoverable via
`response_episode_id(event_id)` → episode namespace, i.e. only if episodic memory is also enabled.
`parrot.security.redaction.redact_text` was not read — it may offer reusable PII patterns.
[cross-lane: type=wiki_query, intent=Does parrot.security.redaction expose category-level detectors reusable as a forbidden-category gate?]

[FW-006] - Wiki ids: `sym:packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py#AgentMemoryMixin.prepare_memory` (1.00), `...#AgentMemoryMixin.complete_memory` (0.95), `file:packages/ai-parrot/src/parrot/memory/agent_memory/__init__.py` (1.00).
- `MemoryEvent.kind` is a closed set (`tool`, `response`, `user_knowledge`) per FEAT-892 line 139. The source's `IntentionFilter` "evalúa triggers de evento sobre `MemoryEvent` recientes" has only these three kinds to match on — an `EventTrigger(kind, match)` such as "cuando llegue la factura de X" has no event source in the current contract.
- `MemoryRequestScope` documented fields: tenant, agent, optional user/session/room/crew/model, turn id, identity provenance. No timezone is documented; the source assumes "fechas en la zona horaria del scope".
- Explicit, same-turn user acts (list/confirm/reschedule/cancel/forget) fit the `AgentMemoryToolkit` surface (scope bound from runtime), which is where `memory_forget` already lives, rather than the extraction path.
- The 2000-token total with four weights is small: two more blocks (`pending_intentions`, `user_schemas`) compete with a `user_context_tokens` hard ceiling of 600.
- [cross-lane: type=read, intent=agent_memory/models.py — confirm MemoryRequestScope has no timezone field and the exact MemoryEvent.kind Literal; unified/context.py — section names/order in the assembler]
