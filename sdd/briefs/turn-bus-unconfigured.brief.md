---
kind: brief
slug: turn-bus-unconfigured
key: turn-bus-unconfigured
base_branch: dev
source:
  type: text
  ref: "user report 2026-12-01 — ERROR 'Turn persistence not started' on every server start"
  url: null
jira_issue_key: null
ledger_issue: null
created: '2026-12-01'
---

# Brief: An unconfigured turn bus is "disabled", not a startup ERROR

## Problem

Every server start on a host that never configured the FEAT-886 turn bus logs an ERROR with a full traceback:

```
[ERROR] 2026-12-01 18:49:06,907 Parrot.Manager(manager.py:3232) :: Turn persistence not started, agents run without ChatStorage: PARROT_TURN_BUS_REDIS_URL is required when turn persistence is enabled
Traceback (most recent call last):
  File ".../parrot/manager/manager.py", line 3230, in _start_turn_persistence
    handle = await setup_turn_persistence(chat_storage)
  File ".../parrot/storage/turn_bus.py", line 312, in setup_turn_persistence
    bus = bus if bus is not None else _build_bus(holder)
  File ".../parrot/storage/turn_bus.py", line 161, in _build_bus
    raise RuntimeError("PARROT_TURN_BUS_REDIS_URL is required when turn persistence is enabled")
RuntimeError: PARROT_TURN_BUS_REDIS_URL is required when turn persistence is enabled
```

Source (user request, verbatim summary): treat "unconfigured" (neither `PARROT_TURN_BUS_REDIS_URL` nor
`PARROT_TURN_BUS_OUTBOX_DIR` set) as "disabled": one log line, no traceback, the server continues exactly as
today. Keep ERROR (with traceback) for real failures: partial configuration, Redis unreachable, outbox directory
not writable — preserving spec Q16 for an actual startup failure.

Dev and local hosts (`env/dev/.env`, `env/local/.env`) set neither variable, so the ERROR is pure noise there and
trains operators to ignore a log line that, in production, means conversations are not being persisted.

## Root cause

The standard `on_startup` path has no opt-in flag: it always calls `BotManager._start_turn_persistence`
(`packages/ai-parrot-server/src/parrot/manager/manager.py:3414`), which calls `setup_turn_persistence`
(`packages/ai-parrot/src/parrot/storage/turn_bus.py:297`). With no bus injected, `setup_turn_persistence` builds
one (`turn_bus.py:312`) and `_build_bus` raises a plain `RuntimeError` as soon as `PARROT_TURN_BUS_REDIS_URL` is
unset (`turn_bus.py:161`); `_resolve_outbox_dir` does the same for `PARROT_TURN_BUS_OUTBOX_DIR`
(`turn_bus.py:64`). `_start_turn_persistence` catches every exception alike and logs it at ERROR with
`exc_info=True` (`manager.py:3227-3233`), as decided in spec Q16
(`sdd/specs/durable-conversation-memory.spec.md:1676`). Nothing distinguishes "never configured" from "configured
but failed", so the intentional absence of the feature is reported as a failure.

## Research findings

- **Symbols touched**: `parrot.storage.turn_bus._build_bus` (only caller: `setup_turn_persistence`),
  `BotManager._start_turn_persistence` (callers: the standard `on_startup` path at `manager.py:3414` and
  `_start_registry_only_persistence` at `manager.py:3332`, which runs only when a host passes
  `setup_registry_only(app, turn_persistence=True)`, `manager.py:3170`).
- **Settings** (`packages/ai-parrot/src/parrot/conf.py:629-632`): `PARROT_TURN_BUS_REDIS_URL` and
  `PARROT_TURN_BUS_OUTBOX_DIR` default to `None`; `turn_bus._setting()` (`turn_bus.py:50`) reads them at call time
  and maps `""` to `None`.
- **Blast radius**: `_build_bus` → `setup_turn_persistence` → the two manager start paths. Tests that pin the current
  behaviour and must stay green:
  `packages/ai-parrot/tests/unit/storage/test_turn_bus_setup.py:76` (`test_setup_requires_writable_outbox`, sets the
  Redis URL → partial config), `test_turn_bus_setup.py:98` (`test_setup_requires_redis_url`, sets the outbox dir →
  partial config), `packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py:204`
  (`test_bus_start_failure_does_not_block_startup`, a plain `RuntimeError` → ERROR). All three match
  `RuntimeError`, so a `RuntimeError` subclass keeps them passing unchanged.
- **Unchanged when disabled**: `ChatStorage` is still initialized and set as `app["chat_storage"]` on the standard
  path (`manager.py:3420`), so stored conversations stay readable; no publisher, hydration source or sequence
  allocator is attached to bots (`_attach_durable_memory` is a no-op while `_durable_memory is None`).
- **Docs**: `wiki/memory/durable-conversation-memory.md:162-170` lists both settings as "unset (required)" and says
  a bus that fails to start is logged at ERROR.
- **Ledger**: `wikitoolkit ledger context` on both files → no relevant open issues. No open PR or brief on this
  topic (`gh pr list --search "turn persistence"` empty; the only related brief, `chatstorage-turn-record-gaps`, is
  complete).

## Decisions

1. **Log level for the unconfigured standard startup: WARNING** (user, 2026-12-01). One line, no traceback. It stays
   visible in production logs, so a deploy that forgot the configuration is still noticed.
2. **Explicit opt-in stays an ERROR** (user, 2026-12-01). A registry-only host that calls
   `setup_registry_only(app, turn_persistence=True)` with neither variable set asked for persistence that cannot be
   honored: ERROR with traceback, as today (spec Q16). Only the flag-less standard startup is downgraded.
3. **"Unconfigured" means both variables unset.** Exactly one set is a partial configuration and keeps today's
   `RuntimeError` and message.
4. **Mechanism**: a `TurnPersistenceNotConfigured(RuntimeError)` raised by `_build_bus` before any side effect, plus
   a public `turn_persistence_configured()` predicate. Subclassing `RuntimeError` keeps every existing caller and test
   that catches `RuntimeError` working. A pre-check in the manager reading `conf` was rejected: the manager tests
   inject `setup_turn_persistence` and would be short-circuited by a `conf` check.
5. Spec Q16 is not reworded: an unconfigured bus is not a bus that "fails to start". The wiki page documents the
   refinement.

## Fix plan

- **HOTFIX-turn-bus-unconfigured-1** — Add `TurnPersistenceNotConfigured` and `turn_persistence_configured()` to
  `turn_bus.py` and raise it from `_build_bus` when both settings are unset. Give
  `BotManager._start_turn_persistence` a keyword-only `required: bool = False`, catch the new exception and log one
  WARNING (or ERROR with traceback when `required`), pass `required=True` from the registry-only opt-in path, update
  the wiki page, and add regression tests in both packages.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/storage/test_turn_bus_setup.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py -q`
