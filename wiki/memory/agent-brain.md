---
title: Agent Brain
summary: Tenant-scoped operational brain for any agent — scope, eligibility, privacy, scheduler lease, admin tools
---

# Agent Brain

## Purpose

The **Agent Brain** is a tenant-scoped operational brain that consolidates an agent's episodic memories into durable semantic knowledge, then retro-feeds that knowledge back into `ask()`. Each brain is scoped by `(tenant, agent)` — the server-resolved tenant of the request and the agent — and lives under `<brain_root>/tenants/<tenant_id>/`.

The scoped model fixes six FEAT-390 defects:

1. **Scope** — the brain was keyed by agent only, mixing tenants
2. **Eligibility** — every conversation turn was eligible, filling the brain with noise
3. **Personal data** — personal content could reach a brain injected for other users
4. **Several workers** — a pair of JSON flags let two workers run cycles on one state file
5. **Exposure** — no limit on who could inspect the brain, and no operator surface
6. **Forgetting** — pages distilled from a forgotten user's episodes stayed in the brain

Phase 2 (page versions, dynamics, promotion) is gated on FEAT-571.

## Public API

- [`BrainService`](ref:parrot.memory.dream.service) — the single facade the memory mixin builds
- [`BrainRegistry`](ref:parrot.memory.dream.scope) — one store per tenant scope
- [`SchedulerLease`](ref:parrot.memory.dream.lease) — one scheduler per agent across processes
- [`is_eligible`](ref:parrot.memory.dream.eligibility) — which episodes may be consolidated
- [`BrainAdminToolkit`](ref:parrot.memory.dream.toolkit) — superuser-only inspection tools

## Configuration & Parameters

### Storage Layout

```
<brain_root>/
├── dream.lock              # SchedulerLease — exclusive lock file
├── tenants/
│   └── <tenant_id>/
│       ├── wiki.db         # BrainStore — SQLite wiki for this scope
│       └── dream_state.json # DreamState — per-scope scheduler state
└── wiki.db                 # Legacy FEAT-390 brain (ignored, logged once)
```

The default `brain_root` is `~/.parrot/brains/<agent-dir>`. `<agent-dir>` is the agent's display name
when that is already a safe path segment. A name that has to be sanitized gets a short hash of the raw
name appended (`Sales Bot` → `Sales-Bot-<hash>`), so it never shares a brain with `Sales-Bot`; a name
with no usable character (for example a non-Latin name) becomes `agent-<hash>`.

### DreamConfig Fields

| Field | Type | Default | Description |
|---|---|---|---|
| `importance_threshold` | `int` | 5 | Minimum episode importance for eligibility |
| `excluded_categories` | `list[str]` | `["user_preference"]` | Episode categories never consolidated |
| `include_unverified_turns` | `bool` | False | Include partial query_resolution episodes |
| `lease_retry_seconds` | `int` | 300 | Standby retry interval for lease acquisition |
| `startup_jitter_seconds` | `int` | 60 | Random jitter before catch-up cycle |
| `failure_backoff_divisor` | `int` | 4 | Backoff divisor after failed cycles |
| `max_groups_per_cycle` | `int` | 20 | Maximum groups distilled per cycle |
| `org_promotion_cycles` | `int` | 3 | Unused in Phase 1: there is no organisation brain |

### What is consolidated

An episode is eligible only when **all** of these hold:

1. It has no `consolidated_into` metadata and is not marked `forgotten` (a fact its user forgot cites it).
2. Its category is not in `excluded_categories`.
3. It is not an unverified conversation turn (`query_resolution` with outcome `partial`), unless
   `include_unverified_turns` is true.
4. Its importance is at least `importance_threshold`, or it has a non-empty `lesson_learned`.

Distillation then applies the privacy rules:

- The prompt forbids personal data. A group the model flags `personal_data: true` is **not
  archived**: no page is written, its episodes stay unconsolidated, and the report counts it in
  `groups_rejected_privacy`.
- The decision must be explicit. A reply without `personal_data`, or with anything but `true` or
  `false`, is refused: no page is written, the report counts the group in `groups_skipped`, and its
  episodes are retried in a later cycle. The log names the invalid field, never the reply's text.
- Without an LLM client, pages are built from `lesson_learned` only. A group with no lesson is
  skipped; raw `situation` / `action_taken` text is never copied. Nothing checks those lessons for
  personal data, so `DreamConfig(heuristic_distill=False)` turns this path off: a runner without a
  client then consolidates nothing and leaves the watermark in place.
- Title and body pass through `redact_text` before they are archived.

### Scheduler lease

One process per agent holds an exclusive `flock` on `<brain_root>/dream.lock` and runs the cycles
for every tenant scope. Other processes stand by and retry every `lease_retry_seconds`. The kernel
releases the lock when the holder exits.

### BrainService Constructor

```python
BrainService(
    agent_id: str,                    # Owning agent identifier
    episodic_store: EpisodicMemoryStore,  # Source of episodes
    brain_root: Path | None = None,   # Default: ~/.parrot/brains/<agent-dir>
    llm_client: Any = None,           # LLM client for distillation
    interval_hours: float = 24.0,     # Cycle interval
    config: DreamConfig | None = None # Tunables
)
```

## Usage Examples

### Enabling the Brain Through FEAT-892 Mixin

```python
from parrot.bots import BasicAgent

class MyAgent(BasicAgent):
    enable_brain = True  # implies episodic storage

# The BrainService is built and started on configure() and accessible via:
# agent.brain_service
```

The mixin builds `BrainService(agent_id=<agent name>, episodic_store=...)` with the default root and
its **own LLM client**, built the same way as the user-memory extraction client:
`memory_extraction_client_factory`, or a fresh client from the agent's LLM configuration, never the
live response client. The brain distills with that client's model. If no independent client can be
built (for example, the agent holds only a live client instance), the mixin logs a warning and sets
`heuristic_distill=False`. The brain then consolidates nothing, because lessons copied without the
LLM's personal-data check are never archived. `cleanup()` drops a brain the mixin built and closes its
client, so the next `configure()` rebuilds it on the live episodic store; an injected `brain_service`
is kept.

### Administrator Tools (Superuser Only)

The agent HTTP handler mounts `BrainAdminToolkit` on the session-scoped `ToolManager` only when PBAC
allows it. `policies/tools.yaml` denies `tool:brain_admin_*` to every group except `superuser`, and
each tool also requires the `brain.admin` permission. Without PBAC, on any error, and on every other
channel, the tools are not mounted. Each tool also refuses to run unless the current request was
itself authorised, because a shared agent can expose one request's `ToolManager` to another.

```python
# As a superuser, you can call:
# - brain_admin_search(query, tenant_id=None)
# - brain_admin_list_pages(tenant_id=None, category=None)
# - brain_admin_read_page(page_id, tenant_id=None)
# - brain_admin_cycle_status()  — lease held, per-scope state, forgotten pages still to delete
# - brain_admin_run_cycle(tenant_id=None)  — trigger a cycle now
```

`search`, `list_pages` and `read_page` never create a scope: an unknown tenant id gives an empty result.
(The agent's own search does create it; that is how the scheduler learns a tenant.) A
`pending_forgotten_pages` count that stays above zero in `cycle_status` means the deletion of those
pages keeps failing, or no process holds the scheduler lease.

### Forget Derived Pages

Delete the pages named by the `consolidated_into` metadata of the given episodes (useful when a
user asks to be forgotten or data is retracted):

```python
# `episodes` are the EpisodicMemory records being forgotten
removed_page_ids = await brain_service.forget_derived(tenant_id, episodes)
```

It returns the ids that no longer exist, whether it deleted them or they were already gone. If a page
cannot be deleted it raises `RuntimeError` naming the ids left, after trying all the others. Call it
again to retry. AI-Parrot itself never calls it: the memory mixin only checks that a brain service
offers it. Code that does call it has to catch that error and retry.

A user's forget reaches the brain without calling it directly. `AgentMemoryToolkit.memory_forget`
(and `wikitoolkit memory forget`) goes through `UnifiedMemoryManager.forget_user_knowledge`, which
commits the forget. The forget queues its source episodes — each `episode:<id>` evidence of the
forgotten fact and of the forget command, and the response episode of each `event:<id>` evidence (the
turn an extracted fact came from) — in `user_derivative_forgets`, keyed by the forgetting principal
(tenant, agent, user) and the episode. The manager then hands over every entry that principal has
queued, whichever forget queued it:

1. marks the principal's own episodes `forgotten`: they are never consolidated again;
2. clears those entries. It also drops each entry whose episode exists but belongs to another user,
   unmarked: no other principal ever reads it, so it can never apply;
3. leaves queued each entry whose episode is not found yet (for example, a response episode recorded
   after the forget), for a later sweep.

Only the principal that queued an entry reads it, so a user who cites another user's episode never
gets it marked, whatever forget event id either of them uses. A hand-off that fails leaves the
entries queued. The principal's next forget finishes them, and so does
`UnifiedMemoryManager.process_pending_forgets()`. It runs on every `configure()` (the agent mixin) and
every time `AgentMemoryToolkit` opens its manager. It sweeps each principal on its own, so one whose
episodes keep failing never holds up another. Entries are read a page at a time in id order, so
waiting entries never hold up the rest.

User-memory schema 3 brought this keying. Opening a schema-2 database moves each queued entry to every
principal whose forget suppression holds the hash of the episode's `episode:` or `episode/v1/`
reference. A forget hashes exactly the evidence it queues into its own principal's suppression, so that
hash proves the principal cited the episode, whatever forget event id it used. An entry that no
suppression proves is dropped with a WARNING. That covers a suppression replaced since, and an entry
queued from `event:` evidence, since the episode id does not reveal that reference.

The agent's own brain then removes what those episodes were consolidated into.
`BrainService.drain_forgotten()` runs in the process holding the scheduler lease, under the cycle lock,
after every cycle and on every scheduler wake (at most `lease_retry_seconds`, 300 s by default, apart).
It deletes each page named by a forgotten episode's `consolidated_into`, including a page a running
cycle wrote after the forget, and records `forgotten_page_removed` on the episodes once the page is
gone. A deletion that fails stays pending for the next drain; each tenant scope is drained on its own,
so one failing scope never holds up another. So:

- a derived page is hidden from every read, the agent's search and the administrator tools alike, as
  soon as its episodes are marked `forgotten`. Its text stays in `wiki.db` until a drain deletes it,
  which takes a few minutes and a running agent;
- a read that cannot list the forgotten episodes shows nothing: the agent's search returns no brain
  knowledge, and an administrator read fails;
- the brain's own root is used, wherever it lives;
- a failure on either side never undoes the committed forget: the queue (forget side, retried on the
  principal's next forget, the next `configure()` or the next toolkit open) or the episode flags (brain
  side) keep the work for a retry.

Listing forgotten episodes needs the SQLite episode backend, the one `create_memory_manager` builds;
another backend logs one WARNING and its derived pages are neither hidden nor removed.

## Gotchas

- **Tool episodes come from the unified path**: every executed tool attempt becomes a `tool_execution` episode under the request's scope. Its situation is the tool's name (`Tool execution: <tool>`), never the user's question. The result summary and raw error message are not stored; a raised attempt retains only its exception class and classified error type, so text a tool echoes from its input cannot reach the episode. A raised attempt is a failure, a cancelled one is skipped, and the tool's arguments are not stored. Unverified conversation turns are excluded, so an agent that runs no tools and records no lessons gets an empty brain
- **Personal data is self-reported**: detection relies on the model setting `personal_data`; it is not independently verified. A missing answer is refused, but a wrong `false` is not detected
- **Forgetting deletes whole pages**: `forget_derived` and the drain delete a page even when other episodes contributed — another user's lesson distilled into the same page goes with it; the remaining sources are not re-distilled in Phase 1
- **Collection limit**: 5000 episodes per scope per cycle — older eligible episodes can be starved if the backlog is large
- **`flock` is single-host/Linux only**: The scheduler lease uses `fcntl.flock`; cross-host coordination requires external coordination
- **Admin toolkit is per-request**: It is mounted on the session-scoped ToolManager only when PBAC allows; no global registration
- **Policy is enforcing**: `deny_brain_admin_non_superuser` has `enforcing: true` because `allow_superuser_all` also allows the `admin` group, and other rules allow `tool:*`
- **Legacy brains are orphaned**: A FEAT-390 `wiki.db` directly under `brain_root` — or, with the default root, under the raw agent-name directory FEAT-390 used (`~/.parrot/brains/Sales Bot/`) — is detected, logged once as a WARNING, and never read or written — move it under `tenants/<tenant>/` by hand
- **`redact_text` covers secrets, not personal data**: personal data is handled only by the distill prompt and the `personal_data` flag

### Explicit lessons and the request tenant

`record_lesson` (the `EpisodicMemoryToolkit` tool the memory mixin registers) follows the request's
memory scope, the way `cite_memory` and the search tools do. The mixin binds that toolkit to the
agent's static tenant, so a request of another tenant on the same agent is refused: it gets an error
and nothing is written, and its lesson can never reach the static tenant's brain. A request of the
static tenant writes the lesson under its own tenant, agent, room, crew and model, as an agent-level
episode with no user or session. Outside a request the toolkit's configured namespace is used as is.
A multi-tenant agent therefore records explicit lessons for its static tenant only.

## Related

- [Dream Cycle](./dream-cycle.md) — the consolidation pipeline the brain runs
- [Agent Memory](./agent-memory.md) — `enable_brain` and the memory mixin (FEAT-892)
