---
title: Agent Brain
summary: Tenant-scoped operational brain for any agent — scope, eligibility, privacy, scheduler lease, admin tools
---

# Agent Brain

## Purpose

The **Agent Brain** is a tenant-scoped operational brain that consolidates an agent's episodic memories into durable semantic knowledge, then retro-feeds that knowledge back into `ask()`. Each brain is scoped by `(tenant, agent)` — the server-resolved tenant of the request and the agent — and lives under `<brain_root>/tenants/<tenant_id>/`.

The scoped model fixes six FEAT-390 defects:

1. **Cross-tenant leakage** — FEAT-390 stored all tenants in one wiki, risking data exposure
2. **No lease protection** — multiple processes could run dream cycles simultaneously, causing corruption
3. **In-process scheduling only** — restart killed the scheduler; no standby or catch-up
4. **Unverified episodes** — conversation turns without verified outcomes were consolidated
5. **Personal data inclusion** — user preferences could enter shared brains
6. **No admin tools** — operators had no way to inspect or trigger cycles

Phase 2 (page versions, dynamics, promotion) is gated on FEAT-571.

## Public API

- [`BrainService`](ref:parrot.memory.dream.BrainService) — the single facade the memory mixin builds
- [`BrainRegistry`](ref:parrot.memory.dream.BrainRegistry) — one store per tenant scope
- [`SchedulerLease`](ref:parrot.memory.dream.SchedulerLease) — one scheduler per agent across processes
- [`is_eligible`](ref:parrot.memory.dream.is_eligible) — which episodes may be consolidated
- [`BrainAdminToolkit`](ref:parrot.memory.dream.BrainAdminToolkit) — superuser-only inspection tools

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

The default `brain_root` is `~/.parrot/brains/<agent-dir>` where `<agent-dir>` is the agent's display name sanitized to safe path characters.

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
| `org_promotion_cycles` | `int` | 3 | Cycles before page promotion (Phase 1: not implemented) |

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
    enable_episodic_memory = True  # Required for brain
    enable_brain = True            # Enable the brain service

# The BrainService is constructed lazily on configure() and accessible via:
# agent.brain_service
```

### Administrator Tools (Superuser Only)

The `BrainAdminToolkit` is mounted per-request only when PBAC allows it (the `brain.admin` permission is restricted to superusers by `policies/tools.yaml`):

```python
# As a superuser, you can call:
# - brain_admin_search(query, tenant_id=None)
# - brain_admin_list_pages(tenant_id=None, category=None)
# - brain_admin_read_page(page_id, tenant_id=None)
# - brain_admin_cycle_status()  — lease held, known tenants, per-scope state
# - brain_admin_run_cycle(tenant_id=None)  — trigger a cycle now
```

### Forget Derived Pages

Delete pages created from specific episodes (useful when data is corrected or retracted):

```python
# Get episodes, run a cycle, then forget the derived pages
episodes = await episodic_store.get_recent(...)
reports = await brain_service.run_now(tenant_id)
deleted = await brain_service.forget_derived(tenant_id, episodes)
```

## Gotchas

### Eligibility Rules (Spec §7)

- **R8**: Nothing is eligible without tool/outcome episodes — conversation turns without verified outcomes are excluded
- **Personal data is self-reported**: The LLM marks `personal_data=True` when it cannot avoid it; those groups are archived as `category="note"` and never promoted
- **`forget_derived` deletes whole pages**: It removes the page entirely, not just the episode reference
- **Collection limit**: 5000 episodes per scope per cycle — older eligible episodes can be starved if the backlog is large
- **`flock` is single-host/Linux only**: The scheduler lease uses `fcntl.flock`; cross-host coordination requires external coordination
- **Admin toolkit is per-request**: It is mounted on the session-scoped ToolManager only when PBAC allows; no global registration
- **Policy is enforcing**: `deny_brain_admin_non_superuser` has `enforcing: true` because `allow_superuser_all` also covers admin and devops groups
- **Legacy brains are orphaned**: A FEAT-390 `wiki.db` directly under `brain_root` is detected, logged once as a WARNING, and never read or written — move it under `tenants/<tenant>/` by hand
- **`redact_text` covers secrets, not personal data**: Use the wiki's redaction for secrets; personal data is handled through the `personal_data` flag in distillation

## Related

- [Dream Cycle](./dream-cycle.md) — the consolidation pipeline the brain runs
- [Agent Memory](./agent-memory.md) — `enable_brain` and the memory mixin (FEAT-892)