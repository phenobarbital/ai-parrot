---
type: feature
base_branch: dev
projects: [ai-parrot-server, ai-parrot]
tags: [agenttalk, concurrency, multi-tenant, bot-manager, isolation]
e2e:
  policy: none
  reason: Instance resolution and locking inside the AgentTalk handler and BotManager; covered by deterministic unit tests that drive the real handler and manager methods with request doubles and stub bots. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/server/agenttalk-scoped-agents.md, wiki/server/handlers-and-manager.md]
  api_modules: [parrot.manager.scoped]
---

# Feature Specification: AgentTalk scoped agent instances (no cross-user lock)

**Feature ID**: FEAT-969
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
**Target version**: 2.3.0

---

## 1. Motivation & Business Requirements

### Problem Statement

`AgentTalk` resolves one shared instance per system bot (`BotManager._bots[name]`) and, since
TASK-5832 (FEAT-928, 2026-12-01), runs every request of that bot — default tools, streaming, HITL and
background methods — under one `asyncio.Lock` stored on the bot (`agent._http_request_lock`,
`handlers/agent.py:2317`). The lock was the fix for `issue:85f77f0bcac6`: a request mounts the caller's
tool manager and flags on the shared bot, so two concurrent requests could run with each other's tools.

The consequence is that a system bot serves **one turn at a time for the whole deployment**. A turn that
takes one to three minutes (a design agent, a research agent, any long tool loop) blocks every other
user of that bot, in every tenant, until it ends. A host that serves several tenants from one process
makes one tenant wait for another tenant's turn.

The per-user agent model already exists for chat integrations: `AbstractBot.clone_for_user`
(`bots/abstract.py:5606`) gives each user an isolated agent and its docstring states that this "removes
the need for a cross-user lock". Telegram and MS Teams use it; AgentTalk does not, and the base
implementation raises `NotImplementedError` (only `JiraSpecialist` overrides it).

### Goals

- **G1** — A system bot served by AgentTalk runs concurrent turns for different users, different
  sessions and different tenants at the same time. No lock is shared by two scopes.
- **G2** — Each `(tenant, agent, user, session)` scope gets its own agent instance: its own LLM
  client, tool manager and instance attributes. Two tenants never share an instance.
- **G3** — Every agent that the server can rebuild (registry-origin and database-origin) is scoped
  without changes to the agent class. An agent that overrides `clone_for_user` keeps its own cloning.
- **G4** — Scoped instances are bounded and reclaimed: an idle instance is cleaned up after a TTL, one
  user cannot create instances without limit, and no instance is cleaned up while a request uses it.
- **G5** — An agent that must stay a single shared instance can declare so, and the whole behaviour
  can be switched off per deployment. Both fall back to today's serialized path.
- **G6** — Hot reload and shutdown reach scoped instances: a reloaded agent is not served from a stale
  scoped instance, and shutdown cleans every scoped instance.

### Non-Goals (explicitly out of scope)

- The chat WebSocket handler, `handlers/chat.py` and `handlers/stream.py` keep resolving the shared
  bot (`manager.get_bot(name)`); this spec changes the AgentTalk HTTP/SSE path only.
- User-defined bots (`BotManager.get_user_bot`) are already one instance per session; unchanged.
- Agent Studio instances keep their own runtime cache (`manager/studio_cache.py`); unchanged.
- Telegram and MS Teams keep their own `singleton_agent` switch and session-held clones; unchanged.
- The AgentTalk `PATCH`/`PUT`/`GET` configuration endpoints keep reading the shared bot.
- Migrating working memory between a reloaded instance and its predecessor (same contract as
  FEAT-467 `reload_agent`).
- Deferred: a default body for `AbstractBot.clone_for_user` — the server already has two faithful
  construction paths (registry factory, database row); a body in the base class would guess at
  constructor kwargs. Build it only if an agent with no rebuildable origin must be scoped.
- Deferred: a process-wide cap on scoped instances — the per-user cap bounds growth by authenticated
  users. Build it only if a deployment shows memory pressure from the number of distinct users.
- Deferred: removing the per-instance lock for two concurrent requests of the **same** scope — see §8 Q1.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:18fa6289a8c9397bfc585a9f79426f9ff3073fd1970f26c0d9e690da3e9e9152 evaluation_digest=sha256:cc9c65e3bbef62e623ad3559e92f77b548daa02eb0d684c2eeee757b2b1cf78d rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

AgentTalk keeps resolving the shared bot exactly as today (`_resolve_bot`). The change is in
`_run_agent_request`, the single place that takes the lock:

1. It builds the request's **scope**: `(agent name, server-resolved tenant, user id, session id)`.
2. It asks `BotManager.lease_scoped_bot(...)` for that scope's instance. The manager returns a lease on
   a cached instance, or builds one (single-flight per scope), or returns `None` when the request must
   use the shared bot.
3. With a lease, the continuation runs against the **scoped instance**. The existing lock code is
   unchanged, but the lock attribute now lives on an instance that belongs to one scope, so it can
   only serialize two concurrent requests of that same scope (the same conversation submitted twice).
4. Without a lease (shared path) the request runs as today: shared bot, shared lock.
5. The lease is released when the continuation ends — after the stream closes, after a background
   method finishes, and when a HITL turn returns its paused envelope.

A request uses the **shared path** when any of these holds: `AGENT_TALK_SCOPED_AGENTS` is false; the bot
is a user bot (already per session); the bot class sets `scoped_instances = False`; the request has no
authenticated `user_id`; or the manager cannot rebuild the agent (programmatically registered, no
origin). The last case is logged once per agent name at WARNING.

**How a scoped instance is built** (`BotManager._build_scoped_bot`), first match wins:

| Order | Condition | Construction |
|---|---|---|
| 1 | The bot class overrides `clone_for_user` | `await base.clone_for_user(user_context)` |
| 2 | The name has LOCAL registry metadata | `await metadata.get_instance(fresh=True)` — the registry factory, bypassing and not replacing the singleton |
| 3 | The name is in `_bots` without registry metadata (database origin) | `await self._rebuild_database_agent(name)` |
| 4 | None of the above | not rebuildable → shared path |

After construction, in this order: `configure(self.app)` when the instance is not configured; `_tenant_id`
is set to the scope's tenant when it is not `None` (the convention `intent_router` and `glossary`
already read); `_attach_durable_memory`; `await post_login(user_context)`. A failure in any step cleans
the half-built instance with `cleanup_bot_instance` and the request answers 503 — it never falls back
to the shared bot silently, because that would hide the lock again.

The scoped instance keeps the base bot's `name`, so the session keys AgentTalk derives from
`agent_tooling_ref(agent)` (session tool manager, toolkit overrides, dataset context) are the same
ones the `PATCH` endpoints wrote against the shared bot. Conversation history is unaffected: it is
keyed by user and session in the memory backend, not by instance.

**Lifetime.** `ScopedBotCache` holds one entry per scope with a lease count and a last-used time. It is
pure bookkeeping, like `StudioRuntimeCache`: it decides what is reclaimable and the manager does the
cleaning.

- An entry with no lease that is idle longer than `AGENT_TALK_SCOPED_IDLE_TTL` is reclaimable.
- A user holds at most `AGENT_TALK_SCOPED_MAX_PER_USER` entries per tenant. A new scope over the cap
  evicts that user's least-recently-used entry that has no lease; when every entry is leased the
  request is refused with HTTP 429 and a `Retry-After` header.
- `reload_agent(name)` retires every entry of that agent: new requests build from the reloaded
  definition; a retired entry is cleaned when its last lease is released.
- The existing five-minute sweep (`_cleanup_expired_bots`) cleans reclaimable entries; shutdown
  (`_cleanup_all_bots`) cleans all of them.

### Component Diagram

```
AgentTalk.post
   └─ _resolve_bot ───────────────► shared bot (unchanged)
   └─ _run_agent_request
         ├─ resolve_request_tenant(app, request)          [handlers/scope.py]
         ├─ BotManager.lease_scoped_bot(base, user_context)
         │      ├─ ScopedBotCache.lease / reserve          [manager/scoped.py — new]
         │      └─ _build_scoped_bot
         │            ├─ base.clone_for_user(ctx)          (class override)
         │            ├─ BotMetadata.get_instance(fresh=True)   (registry origin)
         │            └─ _rebuild_database_agent(name)     (database origin)
         ├─ lease is None  → shared bot + shared lock      (today's path)
         └─ lease          → scoped bot + its own lock → _post_with_agent → release

BotManager._cleanup_expired_bots ──► ScopedBotCache.reclaimable() ──► cleanup_bot_instance
BotManager.reload_agent ───────────► ScopedBotCache.retire_agent(name)
BotManager._cleanup_all_bots ──────► ScopedBotCache.all_entries()
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AgentTalk._run_agent_request` (`handlers/agent.py:2315`) | modified | Leases the scoped instance, runs the continuation against it, releases in `finally` |
| `resolve_request_tenant` (`handlers/scope.py:150`) | uses | Server-resolved tenant; a denying resolver's `HTTPException` propagates |
| `BotManager` (`manager/manager.py:243`) | extended | `lease_scoped_bot`, `release_scoped_bot`, `_build_scoped_bot`; sweep, reload and shutdown hooks |
| `BotMetadata.get_instance` (`registry/registry.py:110`) | modified | New keyword-only `fresh` argument |
| `BotManager._rebuild_database_agent` (`manager/manager.py:1196`) | uses | Builds a database-origin instance without installing it |
| `AbstractBot.clone_for_user` / `post_login` (`bots/abstract.py:5606` / `:5584`) | uses | Called with an HTTP `UserContext` |
| `UserContext` (`auth/context.py:39`) | extended | New optional `tenant` field |
| `cleanup_bot_instance` (`manager/manager.py:224`) | uses | Timeout-bounded, never raises |
| `StudioRuntimeCache` (`manager/studio_cache.py:31`) | pattern | Lease / reclaim bookkeeping model; not reused (its entries are Studio-specific: `agent_id`, `version`, `asset_dir`) |

### Data Models

```python
# packages/ai-parrot-server/src/parrot/manager/scoped.py
@dataclass(frozen=True)
class BotScope:
    agent: str
    tenant: str | None
    user_id: str
    session_id: str | None

@dataclass
class ScopedBotEntry:
    scope: BotScope
    bot: "AbstractBot"
    leases: int = 0
    last_used: float = 0.0
    retired: bool = False
    cleaned: bool = False
```

### New Public Interfaces

```python
# packages/ai-parrot-server/src/parrot/manager/manager.py
class BotManager:
    async def lease_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> ScopedBotEntry | None: ...
    async def release_scoped_bot(self, entry: ScopedBotEntry) -> None: ...

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot:
    scoped_instances: bool = True

# packages/ai-parrot/src/parrot/auth/context.py
class UserContext:
    tenant: Optional[str] = None
```

Configuration (`parrot/conf.py`): `AGENT_TALK_SCOPED_AGENTS` (bool, default `True`),
`AGENT_TALK_SCOPED_IDLE_TTL` (seconds, default `1800`), `AGENT_TALK_SCOPED_MAX_PER_USER` (default `8`).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Scope inputs | R6 | `UserContext` — verified: `packages/ai-parrot/src/parrot/auth/context.py:39`; `AbstractBot` attributes — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:291`; `config.getint` — verified: `packages/ai-parrot/src/parrot/conf.py:234` | G2, G5, AC4, AC9 | one dataclass field, one class attribute, three config keys | ~12 |
| M2: Fresh registry instance | R6 | `BotMetadata.get_instance` — verified: `packages/ai-parrot/src/parrot/registry/registry.py:110` | G3, AC5 | one keyword-only argument, two guarded branches | ~10 |
| M3: ScopedBotCache | R7 | Pattern `StudioRuntimeCache` — verified: `packages/ai-parrot-server/src/parrot/manager/studio_cache.py:31`. Nothing covers a scope-keyed lease cache: Does NOT Exist `parrot.manager.scoped` (query: `grep -rn "class .*BotScope\|ScopedBot" --include=*.py packages/*/src`) | G2, G4, AC6, AC7, AC8 | 2 dataclasses, 1 class, 1 exception | ~130 |
| M4: BotManager scoped lifecycle | R7 | `_rebuild_database_agent` — verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:1196`; `cleanup_bot_instance` — verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:224`; `_attach_durable_memory` — verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:3326`. Nothing leases a per-scope instance: Does NOT Exist `BotManager.lease_scoped_bot` (query: `grep -rn "get_scoped_bot\|lease_scoped_bot" --include=*.py packages/*/src`) | G2, G3, G4, G6, AC5, AC8, AC11, AC12 | 3 methods, 1 exception, 3 hook call sites | ~120 |
| M5: AgentTalk scoped request | R7 | `_run_agent_request` — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:2315`; `resolve_request_tenant` — verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:150`. Nothing resolves a per-scope agent in the handler: Does NOT Exist `AgentTalk._lease_scoped_agent` (query: `grep -n "scoped" packages/ai-parrot-server/src/parrot/handlers/agent.py`) | G1, G2, G5, AC1, AC2, AC3, AC9, AC10, AC13 | 1 private method, 1 modified method | ~70 |
| M6: Documentation | R7 | `wiki/server/handlers-and-manager.md` exists. Nothing documents scoped instances: Does NOT Exist `wiki/server/agenttalk-scoped-agents.md` (query: `ls wiki/server`) | §10 | 1 page, 1 section | ~0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 3 · est. new LOC ~342

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Scope inputs | yes | Field, attribute and config names and defaults fixed in the skeleton | — |
| M2: Fresh registry instance | yes | Argument name, default and the two branches fixed in the skeleton | — |
| M3: ScopedBotCache | yes | Dataclasses, method signatures and every reclaim rule fixed in the skeleton and §2 Lifetime | — |
| M4: BotManager scoped lifecycle | yes | Build order, post-construction order, failure handling and hook sites fixed in §2 and the skeleton | — |
| M5: AgentTalk scoped request | no | — | Security-sensitive handler path (isolation between users and tenants); the lease/lock interplay with background, streaming and HITL continuations needs judgment |
| M6: Documentation | yes | Page paths and required content fixed in §10 | — |

### Module 1: Scope inputs
- **Path**: `packages/ai-parrot/src/parrot/auth/context.py`, `packages/ai-parrot/src/parrot/bots/abstract.py`, `packages/ai-parrot/src/parrot/conf.py`
- **Responsibility**: Carry the tenant in the identity snapshot; let an agent class opt out; declare the three settings.
- **Depends on**: nothing
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot/src/parrot/auth/context.py  (modifies :39)
  @dataclass(frozen=True)
  class UserContext:  # verified: packages/ai-parrot/src/parrot/auth/context.py:39
      tenant: Optional[str] = None
      """Server-resolved tenant of the user, or None for the global scope. Never client input."""

  # packages/ai-parrot/src/parrot/bots/abstract.py  (modifies the AbstractBot class body, after :291)
  class AbstractBot:
      scoped_instances: bool = True
      """False keeps this agent a single shared instance on AgentTalk (requests are serialized)."""

  # packages/ai-parrot/src/parrot/conf.py  (after :234)
  AGENT_TALK_SCOPED_AGENTS: bool        # config.getboolean, fallback True
  AGENT_TALK_SCOPED_IDLE_TTL: int       # config.getint, fallback 1800 (seconds)
  AGENT_TALK_SCOPED_MAX_PER_USER: int   # config.getint, fallback 8
  ```

### Module 2: Fresh registry instance
- **Path**: `packages/ai-parrot/src/parrot/registry/registry.py`
- **Responsibility**: Build a new instance from the registered factory without returning or replacing the singleton.
- **Depends on**: nothing
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot/src/parrot/registry/registry.py  (modifies :110)
  class BotMetadata:
      async def get_instance(self, *args, fresh: bool = False, **kwargs) -> AbstractBot:  # verified: registry.py:110
          """Get or create an instance of the bot.

          With ``fresh=True`` the singleton shortcut is skipped and the built instance is NOT stored in
          ``self._instance``: the caller owns it. ``fresh`` is never forwarded to the factory. Every other
          step (kwargs merge, MCP servers, vector store, ``configure()`` for non-startup agents, lifecycle
          events) is identical. Raises ``RemoteAgentNotInstantiable`` for a non-LOCAL agent and
          ``ValueError`` when the factory fails, as today.
          """
  ```

### Module 3: ScopedBotCache
- **Path**: `packages/ai-parrot-server/src/parrot/manager/scoped.py` (new)
- **Responsibility**: Synchronous bookkeeping of scoped instances — lookup, single-flight reservation, leases, per-user cap, idle and retired reclaim. It never awaits and never calls `cleanup()`.
- **Depends on**: nothing
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot-server/src/parrot/manager/scoped.py  (new)
  @dataclass(frozen=True)
  class BotScope:
      """Identity of one scoped instance. ``tenant`` None is the global scope; ``user_id`` is never empty."""
      agent: str
      tenant: str | None
      user_id: str
      session_id: str | None

  @dataclass
  class ScopedBotEntry:
      """One built scoped instance. ``cleaned`` is the identity guard: a cleaned entry is never returned."""
      scope: BotScope
      bot: "AbstractBot"
      leases: int = 0
      last_used: float = 0.0
      retired: bool = False
      cleaned: bool = False

  class ScopedBotLimitError(Exception):
      """The user holds ``max_per_user`` scoped instances and all of them are in use."""
      retry_after: int

  class ScopedBotCache:
      """Decides what exists and what is reclaimable; the manager builds and cleans."""

      def __init__(self, *, idle_ttl: float, max_per_user: int, clock: Callable[[], float] = time.monotonic) -> None:
          """``max_per_user`` counts live entries of one ``(tenant, user_id)`` across agents and sessions."""

      def lease(self, scope: BotScope) -> ScopedBotEntry | None:
          """Return the live entry of ``scope`` with one more lease and a fresh ``last_used``, or None."""

      def pending(self, scope: BotScope) -> "asyncio.Future[ScopedBotEntry] | None":
          """The in-flight build of ``scope``, so a concurrent request awaits it instead of building twice."""

      def reserve(self, scope: BotScope) -> tuple["asyncio.Future[ScopedBotEntry]", list[ScopedBotEntry]]:
          """Register an in-flight build and return the entries evicted to make room.

          Evicts the least-recently-used unleased entries of the same ``(tenant, user_id)`` until the user
          is under ``max_per_user``. Raises ``ScopedBotLimitError`` when the user is at the cap and every
          entry is leased; nothing is reserved in that case.
          """

      def install(self, scope: BotScope, bot: "AbstractBot") -> ScopedBotEntry:
          """Store the built instance with one lease, resolve the pending future and return the entry."""

      def fail(self, scope: BotScope, exc: BaseException) -> None:
          """Drop the reservation of a failed build and propagate ``exc`` to its waiters."""

      def release(self, entry: ScopedBotEntry) -> bool:
          """Drop one lease. Returns True when the entry is retired and now has no lease (clean it now)."""

      def retire_agent(self, agent: str) -> list[ScopedBotEntry]:
          """Detach every entry of ``agent`` so new requests build anew; return those with no lease."""

      def reclaimable(self) -> list[ScopedBotEntry]:
          """Detach and return unleased entries idle past ``idle_ttl`` and unleased retired entries."""

      def all_entries(self) -> list[ScopedBotEntry]:
          """Every entry not yet cleaned (live and retired) — what shutdown must clean."""
  ```

### Module 4: BotManager scoped lifecycle
- **Path**: `packages/ai-parrot-server/src/parrot/manager/manager.py`
- **Responsibility**: Build, lease, release, sweep, retire and shut down scoped instances.
- **Depends on**: Module 1 (`UserContext.tenant`, config keys, `scoped_instances`), Module 2 (`fresh`), Module 3
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot-server/src/parrot/manager/manager.py  (modifies class BotManager, :243)
  class ScopedBotBuildError(Exception):
      """A scoped instance could not be built for a rebuildable agent."""

  class BotManager:  # verified: packages/ai-parrot-server/src/parrot/manager/manager.py:243
      async def lease_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> ScopedBotEntry | None:
          """Return a lease on the instance of ``base`` scoped to ``user_context``, or None for the shared path.

          None when ``AGENT_TALK_SCOPED_AGENTS`` is false, ``base.scoped_instances`` is false,
          ``user_context.user_id`` is empty, or the agent has no rebuildable origin (logged once per name
          at WARNING). A concurrent request for the same scope awaits the one build. Evicted and failed
          instances are cleaned with ``cleanup_bot_instance``.

          Raises:
              ScopedBotLimitError: the user is at the cap with every instance in use.
              ScopedBotBuildError: construction, configure or post_login failed; the half-built
                  instance was cleaned. The caller must NOT fall back to the shared bot.
          """

      async def release_scoped_bot(self, entry: ScopedBotEntry) -> None:
          """Release one lease; clean the instance when it was retired and this was its last lease. Never raises."""

      async def _build_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot | None:
          """Build one instance in the order of §2 (clone_for_user override → registry fresh → database row).

          Returns None when no path applies. Then: ``configure(self.app)`` if not configured, ``_tenant_id``
          when the tenant is not None, ``_attach_durable_memory``, ``post_login(user_context)``
          (``NotImplementedError`` tolerated). The instance keeps ``base.name``; a clone whose name differs
          is rejected with ``ScopedBotBuildError``.
          """
  ```
  Hook sites (no new public symbol): `reload_agent` calls `retire_agent(name)` after the swap and
  cleans the returned entries; `_cleanup_expired_bots` cleans `reclaimable()` on each pass;
  `_cleanup_all_bots` cleans `all_entries()`.

### Module 5: AgentTalk scoped request
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: Run each request against its scope's instance and release it when the continuation ends.
- **Depends on**: Module 4
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies :2315)
  class AgentTalk:
      async def _run_agent_request(self, agent: AbstractBot, **kwargs: Any) -> web.Response:  # verified: agent.py:2315
          """Run the request against the caller's scoped instance, or the shared bot on the shared path.

          The lock is the one stored on the instance the request runs against: a scoped instance's lock is
          private to its scope; the shared bot's lock serializes the shared path as before. The lease is
          released in ``finally`` — after streaming, background completion, cancellation and HITL pause.
          ``ScopedBotLimitError`` → HTTP 429 with ``Retry-After``; ``ScopedBotBuildError`` → HTTP 503
          with a fixed, non-sensitive message. Neither falls back to the shared bot.
          """

      async def _lease_scoped_agent(
          self, agent: AbstractBot, *, user_id: Optional[str], user_session: Optional[str], is_user_bot: bool
      ) -> "ScopedBotEntry | None":
          """Build the HTTP ``UserContext`` (channel ``"http"``, server-resolved tenant) and lease the scope.

          Returns None for a user bot or when no BotManager is installed. The tenant comes only from
          ``resolve_request_tenant(app, request)``; a denying resolver's ``HTTPException`` propagates.
          """
  ```

### Module 6: Documentation
- **Path**: `wiki/server/agenttalk-scoped-agents.md` (new), `wiki/server/handlers-and-manager.md`
- **Responsibility**: Explain scopes, the shared path, the three settings, the cost of one `configure()` per scope, and how an agent opts out or supplies its own `clone_for_user`.
- **Depends on**: Modules 1–5

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_fresh_instance_bypasses_and_keeps_singleton` | Module 2 | `fresh=True` returns a new object and leaves `_instance` untouched; `fresh` is not passed to the factory |
| `test_fresh_instance_remote_agent_raises` | Module 2 | A non-LOCAL agent still raises `RemoteAgentNotInstantiable` |
| `test_lease_returns_same_entry_and_counts` | Module 3 | Two leases of one scope return one entry with `leases == 2` |
| `test_scopes_differ_by_tenant_user_session` | Module 3 | Entries are distinct when only tenant, only user or only session differs |
| `test_reserve_evicts_user_lru_unleased` | Module 3 | Over the cap, the user's least-recently-used unleased entry is returned for cleanup |
| `test_reserve_at_cap_all_leased_raises` | Module 3 | `ScopedBotLimitError` and nothing reserved |
| `test_cap_is_per_tenant_user` | Module 3 | Another user, or the same user id in another tenant, is not counted |
| `test_reclaimable_idle_only_without_lease` | Module 3 | Idle past TTL with a lease is kept; without a lease is returned |
| `test_retire_agent_defers_leased_entries` | Module 3 | Leased entries are cleaned only when `release` reports the last lease |
| `test_fail_propagates_to_waiters` | Module 3 | A failed build reaches every waiter and leaves no reservation |
| `test_build_order_clone_override_first` | Module 4 | A class overriding `clone_for_user` is cloned through it, not through the registry |
| `test_build_registry_origin_uses_fresh_instance` | Module 4 | Registry agent → `get_instance(fresh=True)`; the shared singleton is unchanged |
| `test_build_database_origin` | Module 4 | A `_bots`-only agent → `_rebuild_database_agent` |
| `test_unbuildable_agent_returns_none_and_warns_once` | Module 4 | Programmatic agent → `None`; one WARNING for two requests |
| `test_build_failure_cleans_instance_and_raises` | Module 4 | `configure` or `post_login` failure → `cleanup_bot_instance` called, `ScopedBotBuildError` |
| `test_scoped_instance_gets_tenant_and_post_login` | Module 4 | `_tenant_id` set for a tenant scope, absent for the global scope; `post_login` receives the context |
| `test_concurrent_first_requests_build_once` | Module 4 | Two concurrent leases of one scope call the factory once |
| `test_reload_retires_scoped_instances` | Module 4 | After `reload_agent`, the next lease builds anew; the old entry is cleaned when released |
| `test_shutdown_cleans_scoped_instances` | Module 4 | `_cleanup_all_bots` cleans every entry |
| `test_opt_out_class_and_setting_use_shared_path` | Module 4 | `scoped_instances = False` or the setting off → `None` |

### Integration Tests

| Test | Description |
|---|---|
| `test_two_users_run_concurrently` | Two requests of different users to one system bot overlap in time (Event-controlled), each on its own instance |
| `test_two_tenants_never_share_instance` | The same user id under two tenants gets two instances and overlapping execution |
| `test_same_scope_requests_are_serialized` | Two concurrent requests of one scope do not overlap |
| `test_lease_released_after_stream_background_cancel_and_pause` | The lease count returns to zero on each of the four exits |
| `test_limit_returns_429_with_retry_after` | Over the cap with every instance leased |
| `test_build_error_returns_503_and_shared_bot_untouched` | A build failure never runs the request on the shared bot |
| `test_shared_path_keeps_shared_lock` | Opted-out agent and anonymous request are serialized as before |
| `test_session_tool_manager_reaches_scoped_instance` | A session tool manager configured by `PATCH` against the shared bot is the one the scoped instance runs with |
| `test_tenant_comes_from_resolver_not_body` | A `tenant` in the body does not change the scope |

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/registry/test_fresh_instance.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_cache.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py
- packages/ai-parrot-server/tests/handlers/test_agent_uploads.py
- packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def stub_bot_factory():
    """Returns a factory of minimal AbstractBot doubles that record configure/post_login/cleanup calls."""

@pytest.fixture
def scoped_cache():
    """ScopedBotCache(idle_ttl=60, max_per_user=2, clock=<controllable fake clock>)."""
```

The handler tests follow `test_agent_uploads.py`: distinct handler instances, one shared bot, and
`asyncio.Event` gates to prove overlap or serialization without sleeping.

---

## 5. Acceptance Criteria

- [ ] **AC1** — Two requests from different users to the same system bot execute concurrently.
- [ ] **AC2** — Two requests for the same agent and user id under different tenants run on different instances, concurrently.
- [ ] **AC3** — Two concurrent requests of the same `(tenant, agent, user, session)` are serialized.
- [ ] **AC4** — The scope's tenant is the value of `resolve_request_tenant(app, request)`; a `tenant` in the request body or query string never changes it.
- [ ] **AC5** — A registry-origin agent and a database-origin agent are scoped with no change to the agent class; the shared instance in `BotManager._bots` and the registry singleton are not replaced or mutated by a scoped build.
- [ ] **AC6** — An instance with no lease that is idle longer than `AGENT_TALK_SCOPED_IDLE_TTL` is cleaned by the manager sweep; an instance with a lease is never cleaned.
- [ ] **AC7** — A user at `AGENT_TALK_SCOPED_MAX_PER_USER` with every instance in use receives HTTP 429 with `Retry-After`; with an idle instance, that instance is evicted and the request proceeds.
- [ ] **AC8** — The lease is released after a streamed response, a background method, a cancelled request and a HITL paused envelope.
- [ ] **AC9** — `scoped_instances = False` on the agent class, `AGENT_TALK_SCOPED_AGENTS=false`, an anonymous request and an agent with no rebuildable origin all use the shared bot under the shared lock.
- [ ] **AC10** — A failed scoped build answers HTTP 503 and the request does not run on the shared bot.
- [ ] **AC11** — After `reload_agent(name)`, the next request of any scope of that agent runs on an instance built from the reloaded definition.
- [ ] **AC12** — Application shutdown calls `cleanup()` on every scoped instance.
- [ ] **AC13** — A session tool manager configured through the AgentTalk `PATCH` endpoint is applied to the scoped instance.
- [ ] All tests in the Validation Contract pass.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] No breaking changes to existing public API (`UserContext(...)` and `get_instance(...)` call sites keep working unchanged).
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `45c9d9de68` (`dev`, 2026-12-04). AgentTalk changed in twelve commits on that day;
> `/sdd-task` MUST re-run every anchor.

### Verified Imports

```python
from parrot.auth.context import UserContext            # verified: packages/ai-parrot/src/parrot/auth/context.py:39
from parrot.conf import BOT_CLEANUP_TIMEOUT             # verified: packages/ai-parrot/src/parrot/conf.py:234
from .scope import resolve_request_tenant, get_scope_resolver   # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:53
from ..tools.context_bound import local_attributes, tool_manager_targets   # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:46
```

### Existing Class Signatures

```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk:
    async def _resolve_bot(self, data: Dict[str, Any]) -> Tuple[Optional[AbstractBot], bool]:   # line 1255 — returns (bot, is_user_bot)
    async def _run_agent_request(self, agent: AbstractBot, **kwargs: Any) -> web.Response:      # line 2315
        # line 2317: lock = getattr(agent, "_http_request_lock", None)
        # line 2321: lock = agent._http_request_lock = asyncio.Lock()
        # line 2322: async with lock:  →  with local_attributes(*tool_manager_targets(agent)):  →  self._post_with_agent(agent, **kwargs)
    async def _post_with_agent(self, agent, *, data, attachments, qs, method_name, user_id,
                               user_session, request_session, is_user_bot) -> web.Response:     # line 2332
    # post(): line 2225 `agent_or_response, is_user_bot = await self._resolve_bot(data)`;
    #         line 2236 builds `self._run_agent_request(agent, data=..., ..., is_user_bot=is_user_bot)`;
    #         a background method wraps that continuation in asyncio.create_task (the task owns the lock lifetime).

# packages/ai-parrot-server/src/parrot/handlers/scope.py
async def resolve_request_tenant(app: Any, request: web.Request) -> str | None:   # line 150 — re-raises web.HTTPException

# packages/ai-parrot-server/src/parrot/manager/manager.py
async def cleanup_bot_instance(bot: "AbstractBot", *, label: str) -> bool:        # line 224 — never raises
class BotManager:                                                                 # line 243
    _bots: Dict[str, AbstractBot]                                                 # line 283
    registry: AgentRegistry                                                       # line 293
    def add_bot(self, bot: AbstractBot) -> None:                                  # line 845
    async def get_bot(self, name: str, new: bool = False, session_id: str = "",
                      request: Optional[web.Request] = None, **kwargs) -> AbstractBot:   # line 858
    async def reload_agent(self, name: str) -> ReloadResult:                      # line 1044
        # line 1087: old_instance = self._bots.pop(name, None)   (swap point)
    async def _rebuild_database_agent(self, name: str) -> AbstractBot:            # line 1196 — builds, does not install; raises AgentReloadError / AgentNotFoundError
    async def get_user_bot(self, request: web.Request, chatbot_id: Any) -> Optional[AbstractBot]:   # line 1273
    async def _cleanup_all_bots(self, app: web.Application) -> None:              # line 1861
    async def _cleanup_expired_bots(self) -> None:                                # line 2886 — loops every 300 s
    def _attach_durable_memory(self, bot: "AbstractBot") -> None:                 # line 3326

# packages/ai-parrot/src/parrot/registry/registry.py
class BotMetadata:
    singleton: bool = False                                                       # line 80
    async def get_instance(self, *args, **kwargs) -> AbstractBot:                 # line 110
        # line 120: `if self.singleton and self._instance is not None: return self._instance`
        # line 235: `if self.singleton: self._instance = instance`
class AgentRegistry:
    def get_metadata(self, name: str) -> Optional[BotMetadata]:                   # line 736
    async def get_instance(self, name: str, request: Optional[web.Request] = None, **kwargs) -> Optional[AbstractBot]:   # line 747

# packages/ai-parrot/src/parrot/auth/context.py
@dataclass(frozen=True)
class UserContext:                                                                # line 39
    channel: str
    user_id: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    session_id: Optional[str] = None                                              # line 67
    metadata: Dict[str, Any] = field(default_factory=dict)

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot:
    tool_manager = ContextBoundAttribute("_shared_tool_manager")                  # line 290
    enable_tools = ContextBoundAttribute("_shared_enable_tools")                  # line 291
    async def post_login(self, user_context: "UserContext") -> None:              # line 5584
    async def clone_for_user(self, user_context: "UserContext") -> "AbstractBot": # line 5606 — raises NotImplementedError

# packages/ai-parrot/src/parrot/bots/jira_specialist.py
class JiraSpecialist:
    async def clone_for_user(self, user_context: UserContext) -> "JiraSpecialist":   # line 509 — the only override

# packages/ai-parrot/src/parrot/tools/spec.py
def agent_tooling_ref(bot: Any) -> str:                                           # line 74 — bot._tooling_ref or bot.name

# packages/ai-parrot-server/src/parrot/manager/studio_cache.py
class StudioRuntimeCache:                                                         # line 31 — pattern only, not imported
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `AgentTalk._lease_scoped_agent` | `resolve_request_tenant(app, request)` | awaited call | `handlers/scope.py:150` |
| `AgentTalk._run_agent_request` | `BotManager.lease_scoped_bot` / `release_scoped_bot` | `self.request.app.get("bot_manager")` | `handlers/agent.py:1264` |
| `BotManager._build_scoped_bot` | `BotMetadata.get_instance(fresh=True)` | `self.registry.get_metadata(name)` | `registry/registry.py:736`, `:110` |
| `BotManager._build_scoped_bot` | `_rebuild_database_agent(name)` | method call | `manager/manager.py:1196` |
| `BotManager._build_scoped_bot` | `base.clone_for_user(user_context)` | only when `type(base).clone_for_user is not AbstractBot.clone_for_user` | `bots/abstract.py:5606` |
| `BotManager` sweep / reload / shutdown | `ScopedBotCache.reclaimable` / `retire_agent` / `all_entries` | method call | `manager/manager.py:2886`, `:1087`, `:1861` |

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.manager.scoped`~~, ~~`BotScope`~~, ~~`ScopedBotEntry`~~, ~~`ScopedBotCache`~~, ~~`ScopedBotLimitError`~~ — created by M3.
- ~~`BotManager.lease_scoped_bot`~~, ~~`BotManager.release_scoped_bot`~~, ~~`ScopedBotBuildError`~~ — created by M4. There is no ~~`BotManager.get_scoped_bot`~~.
- ~~`AgentTalk._lease_scoped_agent`~~ — created by M5.
- ~~`UserContext.tenant`~~ — created by M1; today the tenant is not part of `UserContext`.
- ~~`AbstractBot.scoped_instances`~~ — created by M1.
- ~~`BotMetadata.get_instance(fresh=...)`~~ — created by M2; `AgentRegistry.get_instance` forwards `**kwargs` to the factory, so `fresh` must NOT be passed through it.
- ~~A working `AbstractBot.clone_for_user`~~ — the base raises `NotImplementedError`; do not call it without the override check.
- ~~`AbstractBot._init_kwargs`~~ — only `JiraSpecialist` captures its kwargs; the base class does not.
- ~~`BotManager.get_bot(name, new=True, ...)` as a scoped builder~~ — it exists (`manager.py:889`) but rebuilds from inherited kwargs with deep-copied tools and installs the result in `_bots`; it is not a faithful rebuild and must not be used here.
- ~~`BotManager._rebuild_registry_agent` as a scoped builder~~ — it re-reads the definition from disk and swaps the registry entry; it must not be used here.

### Edit Sites (Blueprint Anchors)

Verified against: `45c9d9de68`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/auth/context.py` | MODIFY | `    session_id: Optional[str] = None` | `context.py:67` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    enable_tools = ContextBoundAttribute("_shared_enable_tools")` | `abstract.py:291` | 1 |
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | `BOT_CLEANUP_TIMEOUT = config.getint("BOT_CLEANUP_TIMEOUT", fallback=20)` | `conf.py:234` | 1 |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `    async def get_instance(self, *args, **kwargs) -> AbstractBot:` | `registry.py:110` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/scoped.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `    async def get_user_bot(` | `manager.py:1273` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `        old_instance = self._bots.pop(name, None)` | `manager.py:1087` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `                # Sweep expired ephemeral bots (FEAT-149).` | `manager.py:2918` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `    async def _cleanup_all_bots(self, app: web.Application) -> None:` | `manager.py:1861` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `    async def _run_agent_request(self, agent: AbstractBot, **kwargs: Any) -> web.Response:` | `agent.py:2315` | 1 |
| `packages/ai-parrot/tests/unit/registry/test_fresh_instance.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_cache.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py` | CREATE | — | — | — |
| `wiki/server/agenttalk-scoped-agents.md` | CREATE | — | — | — |
| `wiki/server/handlers-and-manager.md` | MODIFY | (unverified — check before use) | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- `StudioRuntimeCache` (`manager/studio_cache.py:31`): the cache is synchronous bookkeeping with a
  `cleaned` identity guard; awaiting and cleanup belong to the owner.
- `cleanup_bot_instance` for every cleanup of a scoped instance — never `_safe_cleanup`, whose
  name-keyed idempotency guard (`_cleaned_up`) would skip every instance after the first of one name.
- Event-controlled concurrency tests as in `tests/handlers/test_agent_uploads.py`.
- Fixed, non-sensitive JSON error bodies with `Cache-Control: no-store`, as `agent_rate_limit.py` does.

### Known Risks / Gotchas

- **Cost of the first request of a scope.** A scoped build runs the full `configure()`: LLM client,
  tools, MCP server connections, vector store. For an agent with heavy start-up (a `PandasAgent` that
  loads datasets, an agent with many MCP servers) the first request of every session pays it.
  Mitigation: `scoped_instances = False` on such classes; documented in M6. See §8 Q2.
- **Registry builds are serialized per agent.** `BotMetadata.get_instance` holds `self._lock` for the
  whole build (`registry.py:123`), so first requests of different scopes of one agent build one after
  another. This delays first requests only; it never blocks a running turn.
- **`fresh` must not reach the factory.** `AgentRegistry.get_instance` forwards `**kwargs` to
  `BotMetadata.get_instance`, which merges them into constructor kwargs. M4 calls
  `metadata.get_instance(fresh=True)` directly.
- **Same name, different instance.** `BotManager._cleaned_up`, `_bots` and `_bot_expiration` are keyed
  by name. Scoped instances are never stored in any of them.
- **Session state is still per session, not per instance.** The session tool manager, the session
  `python_pandas` clone and the dataset context live in the user's session and are mounted
  context-locally (`local_attributes`, FEAT-949). That machinery is unchanged and is why AC3 keeps two
  requests of the same scope serialized.
- **Tenant resolver denial.** `resolve_request_tenant` re-raises `web.HTTPException`; the request must
  fail with that status, not continue in the global scope.
- **Client-chosen session ids.** `session_id` may come from the request body, so one user can ask for
  many scopes. The per-user cap (AC7) is the bound; it is a security control and must not be removed.
- **Reload during a turn.** A turn that holds a lease on a retired instance finishes on it (same
  contract as `reload_agent` for in-flight requests) and the instance is cleaned on release.
- **Background methods.** The background task owns the continuation; the lease must be released by
  that task, not by the handler that already answered.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: agenttalk-scoped-agent-instances
entries:
  - id: agenttalk-no-cross-scope-lock
    statement: AgentTalk never holds a lock that is shared by two (tenant, agent, user, session) scopes when the agent can be rebuilt; each scope runs on its own agent instance.
    relation: forbids
    about: [server]
    targets: ["file:packages/ai-parrot-server/src/parrot/handlers/agent.py"]
    contradicts: []
    supersedes: []
    rationale: One per-agent lock makes a system bot serve one turn at a time for the whole deployment, so a long turn of one tenant blocks every other tenant. Memory per instance is an accepted cost.
    rejected_alternatives: ["keep the per-agent lock", "finish request-local isolation on the shared bot and drop the lock", "one instance per tenant shared by its users"]
  - id: scoped-instance-tenant-is-server-resolved
    statement: The tenant of a scoped agent instance is the value the installed scope resolver returns for the request; client input never selects it.
    relation: requires
    about: [server]
    targets: ["file:packages/ai-parrot-server/src/parrot/handlers/agent.py"]
    contradicts: []
    supersedes: []
    rationale: The scope key decides which instance, tools and tenant-bound state a request runs with; a client-supplied tenant would let one tenant run on another tenant's instance.
    rejected_alternatives: ["tenant from the request body", "tenant from UserContext.metadata"]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; `sdd-coder` gives each task its own sub-worktree.
- **Module dependency graph**:
  - M4 → M1 (uses `UserContext.tenant`, `scoped_instances`, the config keys), M4 → M2 (calls
    `get_instance(fresh=True)`), M4 → M3 (owns a `ScopedBotCache`).
  - M5 → M4 (calls `lease_scoped_bot` / `release_scoped_bot`).
  - M6 → M1–M5.
  - M1, M2 and M3 have no edge between them and run concurrently.
- **Shared files**: `manager/manager.py` is modified only by M4; `handlers/agent.py` only by M5. Each
  new test file belongs to one module.
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: none must merge first. `handlers/agent.py` is under active change
  (FEAT-949, FEAT-960 merged on 2026-12-04); rebase M5 on the current `dev` before starting it.

---

## Consequences

<!-- decision-audit: input_digest=sha256:18fa6289a8c9397bfc585a9f79426f9ff3073fd1970f26c0d9e690da3e9e9152 evaluation_digest=sha256:cc9c65e3bbef62e623ad3559e92f77b548daa02eb0d684c2eeee757b2b1cf78d rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock@1, adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved@1; scope: file:packages/ai-parrot-server/src/parrot/handlers/agent.py; message: adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock and adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved share targets and about without an explicit link
- `potential-conflict` [advisory]; waived_by: not recorded; participants: adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock@1, adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved@1; scope: file:packages/ai-parrot-server/src/parrot/handlers/agent.py; message: adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock (forbids) and adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved (requires) govern overlapping scope

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, server, skills, tools
- Unmapped tags: agenttalk, bot-manager, concurrency, isolation, multi-tenant
- Targets resolved: 1/1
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
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "agenttalk",
      "bot-manager",
      "concurrency",
      "isolation",
      "multi-tenant"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:cc9c65e3bbef62e623ad3559e92f77b548daa02eb0d684c2eeee757b2b1cf78d",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:08231076cd330dcd005f5b793fcb61ecd86062601871b230c118c813c2a1d795",
      "kind": "possible-supersession",
      "message": "adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock and adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot-server/src/parrot/handlers/agent.py"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:af9fcca2abc23cebd68f593d08013ab63dbf7d8fa801adbfb54a6e82c611827b",
      "kind": "potential-conflict",
      "message": "adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock (forbids) and adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved (requires) govern overlapping scope",
      "participants": [
        {
          "decision_id": "adr:spec:agenttalk-scoped-agent-instances#agenttalk-no-cross-scope-lock",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:agenttalk-scoped-agent-instances#scoped-instance-tenant-is-server-resolved",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot-server/src/parrot/handlers/agent.py"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:18fa6289a8c9397bfc585a9f79426f9ff3073fd1970f26c0d9e690da3e9e9152",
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
    "structural_revision": "sha256:b5082750b82f895ae2ab2bc74112acad354c90a97af243a42c206148336fbba5",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] **Q1** — Two concurrent requests of the same scope stay serialized by the instance's own lock
  (AC3), because the per-session state AgentTalk mounts is shared by them. Should that lock be removed
  too, so the same conversation can run two turns at once? Default in this spec: keep it. — *Owner: Jesus Lara*
- [ ] **Q2** — Should `PandasAgent` (and other classes with heavy start-up) ship with
  `scoped_instances = False`, or be scoped like every other agent and pay one dataset load per
  session? Default in this spec: no class opts out; it is a per-class decision made after measuring. — *Owner: Jesus Lara*
- [ ] **Q3** — Are the defaults right: idle TTL 1800 s and 8 instances per user and tenant? — *Owner: Jesus Lara*
- [ ] **Q4** — Anonymous requests (no `user_id`) use the shared path and its lock. Is there a deployment
  that serves AgentTalk without authentication and needs scoping by session alone? — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document and no intake run; the spec was written from a direct request)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/agenttalk-scoped-agents.md` — create: what a scope is, when a request uses the shared
    path, the three settings, the first-request cost, the 429/503 responses, how an agent opts out
    (`scoped_instances = False`) or supplies its own `clone_for_user`.
  - `wiki/server/handlers-and-manager.md` — update: `BotManager` scoped lifecycle (lease, sweep, reload, shutdown).
- **API modules**:
  - `parrot.manager.scoped`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (brainstorm held in navigator-report-builder) |
| 0.2 | 2026-12-04 | Juan (approval) | Approved; Q1–Q4 run with the spec's stated defaults (still open for Jesus Lara) |
