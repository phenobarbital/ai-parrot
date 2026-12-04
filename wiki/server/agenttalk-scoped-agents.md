---
title: "AgentTalk scoped agent instances"
summary: "One agent instance per (tenant, agent, user, session) on AgentTalk, so long turns never block other users."
---

# AgentTalk scoped agent instances

## Purpose

`AgentTalk` used to run every HTTP request of an agent on one shared instance guarded by a per-instance lock, so
one user's long turn blocked every other user of that agent. With scoped instances each *scope* — the tuple
`(tenant, agent, user, session)` — gets its own instance of the agent, built on first use. Different users and
different tenants run concurrently; requests of the **same** scope are still serialized by that instance's own lock.

A request uses the **shared** instance instead (previous behaviour) when:

- `AGENT_TALK_SCOPED_AGENTS` is off, or the agent class sets `scoped_instances = False`;
- the caller is anonymous (empty `user_id`);
- the agent is a user bot, or no `BotManager` is installed;
- the agent has no scoped construction path (a warning is logged once per agent).

## Public API

- [`ScopedBotCache`](ref:parrot.manager.scoped.ScopedBotCache) — lease bookkeeping (lookup, single-flight reservation, per-user cap, idle/retired reclaim)
- [`BotScope`](ref:parrot.manager.scoped.BotScope) — scope identity
- `BotManager.lease_scoped_bot(base, user_context)` / `release_scoped_bot(entry)` — what `AgentTalk._run_agent_request` calls around every request

## Configuration & Parameters

| Setting | Default | Meaning |
|---|---|---|
| `AGENT_TALK_SCOPED_AGENTS` | `True` | Master switch; off restores the single shared instance |
| `AGENT_TALK_SCOPED_IDLE_TTL` | `1800` s | An unleased instance idle longer than this is cleaned by the 5-minute sweep |
| `AGENT_TALK_SCOPED_MAX_PER_USER` | `8` | Live scoped instances per `(tenant, user)` across agents and sessions |

- `AbstractBot.scoped_instances` (class attribute, default `True`): set `False` to keep a heavy agent a single shared instance.
- `UserContext.tenant`: the server-resolved tenant (`resolve_request_tenant`); never read from the request body or query string.

A scoped instance is built, in order, by: a `clone_for_user` override on the agent class; a fresh registry instance
(`BotMetadata.get_instance(fresh=True)`, the registry singleton is untouched); or the database row of a database agent.
It is then configured, tagged with the tenant, wired to durable memory and given `post_login(user_context)`.

## Usage Examples

```python
class HeavyAgent(BasicAgent):
    scoped_instances = False  # one shared instance, requests serialized as before


class MyAgent(BasicAgent):
    async def clone_for_user(self, user_context):
        # take precedence over the registry/database build path
        return MyAgent(name=self.name, **self._build_kwargs)
```

## Gotchas

- The first request of a scope pays one `configure()` (LLM client, tools, vector store); later requests reuse it.
- Builds of the same registry agent are serialized by the registry metadata lock; concurrent first requests of one scope build once.
- Requests of the same scope are still serialized (per-instance lock): a second tab of the same session waits.
- At the per-user cap the least-recently-used *idle* instance is evicted; if all are in use the request gets **429** with `Retry-After`.
- A failed scoped build answers **503** with a fixed message and never falls back to the shared instance.
- `reload_agent(name)` retires scoped instances: idle ones are cleaned now, in-use ones when their last lease is released; the next request builds anew.
- Shutdown cleans every scoped instance. Scoped instances never live in `BotManager._bots`.
- The tenant is server-resolved only; a `tenant` in the body is ignored. If `resolve_request_tenant` fails, the request runs on the user's global scope (tenant `None`), as the spec defines.
- Without Redis, conversation history lives in memory per scoped instance and is lost when the instance goes: idle TTL cleanup (30 min), LRU eviction and `reload_agent`.
- `get_instance(fresh=True)` builds serialize per agent under `BotMetadata._lock`.
- Which agents are scoped is decided before any cache reservation: a `clone_for_user` override, LOCAL registry metadata, or a database-loaded agent. Anything else (for example an agent added with `add_bot()`) is served through the shared instance and never counts against the per-user cap nor evicts an idle instance.
- Scoped instances are configured against the app and receive the app-level data-plane guard (a guard the bot already carries is kept).
- A build that is in flight while `reload_agent` runs serves its request once and is never cached, so a scope never has two live instances; the stale one is cleaned on its last release.
- If the request that is building an instance is cancelled, waiters of the same scope retry the build instead of failing with 503. Cleanup of detached instances is shielded against cancellation.
- `PATCH`/`PUT`/`GET` configuration endpoints, chat, stream and WebSocket handlers still use the shared instance.

## Related

- [Server layer: BotManager and handlers](handlers-and-manager.md)
