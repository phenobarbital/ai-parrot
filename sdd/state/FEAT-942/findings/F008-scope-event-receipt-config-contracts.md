---
id: F008
query_id: Q031
type: read
intent: "MemoryRequestScope, MemoryEvent, MemoryWriteReceipt, AgentMemoryConfig: exact fields, receipt statuses, budgets, timezone."
executed_at: 2026-12-03T02:08:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-009]
---

# F008 — Facade contracts: frozen scope (no timezone), closed event kinds, closed receipt shape, two config layers

## Summary

Source claims CONFIRMED: `MemoryRequestScope` is frozen/`extra="forbid"`; `event_id` is retry-stable
(`response_event_id` is a pure hash of agent/user/session/turn); `MemoryWriteReceipt.status` has exactly
applied|duplicate|conflict|ignored|storage_unavailable; evidence prefixes are `chatstorage/v1/` (5 parts,
tenant first) and `event:`. Corrections to the source: (1) the scope has NO timezone or locale field, so
"validar fechas en la zona horaria del scope" has nothing to read; (2) the receipt has no `reason` field —
"motivos nuevos" must go into `failures: tuple[str, ...]` or a schema change to a frozen model;
(3) `MemoryEvent.kind` is a closed Literal tool|response|user_knowledge — an intention/schema command needs
a new kind or a separate path; (4) flags live in TWO models: `AgentMemoryConfig` (agent-facing) is
translated into `MemoryConfig` by `_manager_config`, so every new flag/budget is added in both plus the
mapping; (5) `AgentMemoryConfig` is `extra="forbid"`. Budgets today: `max_context_tokens=2000`, per-source
knobs 600/600/400/400 turned into relative weights; `max_user_records=20`.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  lines: 34-73
  symbol: `AgentMemoryConfig`
  excerpt: |
    model_config = ConfigDict(extra="forbid")
    enable_episodic_memory: bool = False
    enable_user_memory: bool = False
    enable_brain: bool = False
    max_context_tokens: int = Field(default=2000, ge=0)
    user_context_tokens: int = Field(default=600, ge=0, ...)
    user_memory_priority: Literal["high", "normal"] = "high"
    episodic_backend: Literal["sqlite"] = "sqlite"
    storage_path: str | None = None
    max_user_records: int = Field(default=20, ge=0, le=100)

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  lines: 89-103
  symbol: `MemoryRequestScope`
  excerpt: |
    model_config = ConfigDict(frozen=True, extra="forbid")
    tenant_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    user_id: str | None = None
    session_id: str | None = None
    room_id: str | None = None
    crew_id: str | None = None
    turn_id: str = Field(min_length=1)
    identity_provenance: Literal["server_resolved", "runtime_derived"]

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  lines: 122-134
  symbol: `MemoryRequestScope.response_event_id`
  excerpt: |
    for value in (self.agent_id, self.user_id, self.session_id, self.turn_id):
        encoded = b"\x00" if value is None else b"\x01" + value.encode("utf-8")
    return f"resp-{digest.hexdigest()}"

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  lines: 15-16
  symbol: `CHAT_STORAGE_REF_PREFIX`
  excerpt: |
    CHAT_STORAGE_REF_PREFIX = "chatstorage/v1/"
    EVENT_REF_PREFIX = "event:"

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  lines: 137-170
  symbol: `ChatStorageEvidenceRef`
  excerpt: |
    tenant_id: str; agent_name: str; user_id: str; session_id: str; turn_id: str
    def to_reference(self) -> str:
        return CHAT_STORAGE_REF_PREFIX + "/".join(quote(part, safe="") for part in self._parts())

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  lines: 173-183
  symbol: `MemoryEvent`
  excerpt: |
    event_id: str = Field(min_length=1, max_length=256)
    kind: Literal["tool", "response", "user_knowledge"]
    scope: MemoryRequestScope
    observed_at: datetime
    evidence_refs: tuple[str, ...] = Field(default=(), max_length=32)
    payload: dict[str, Any] = Field(default_factory=dict, max_length=32)

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  lines: 200-211
  symbol: `MemoryWriteReceipt`
  excerpt: |
    status: Literal["applied", "duplicate", "conflict", "ignored", "storage_unavailable"]
    episode_ids: tuple[str, ...] = ()
    knowledge_ids: tuple[str, ...] = ()
    review_ids: tuple[str, ...] = ()
    failures: tuple[str, ...] = ()

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/factory.py`
  lines: 100-133
  symbol: `_manager_config`
  excerpt: |
    manager_config = MemoryConfig(
        enable_user_memory=config.enable_user_memory,
        user_max_records=config.max_user_records,
        user_context_tokens=config.user_context_tokens,
        user_priority=config.user_memory_priority)
    shares = {"episodic_weight": ..., "skill_weight": ..., "brain_weight": ..., "user_weight": config.user_context_tokens}

- path: `packages/ai-parrot/src/parrot/bots/base.py`
  lines: 194-211
  symbol: `_memory_request_scope`
  excerpt: |
    tenant_id = current_tenant.get() or getattr(self, "tenant_id", None) or "default"
    return MemoryRequestScope(tenant_id=str(tenant_id), agent_id=self.name, user_id=scoped_user_id,
        session_id=session_id, turn_id=turn_id,
        identity_provenance="server_resolved" if current_tenant.get() is not None else "runtime_derived")

## Notes

The enclosing method name at `bots/base.py:196-211` was not read (only its body) — the symbol name above is
a placeholder; verify before citing. `evidence_refs` on events is capped at 32, as on knowledge records.
`_evidence_available` (FC-002) requires chatstorage refs to match the CURRENT session — an offline induction
runner has no session, so schema evidence should cite `knowledge_id`s, not re-validate chatstorage refs.
