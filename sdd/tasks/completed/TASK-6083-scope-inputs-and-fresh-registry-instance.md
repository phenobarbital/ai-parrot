# TASK-6083: Scope inputs (UserContext.tenant, scoped_instances, settings) and fresh registry instance

**Feature**: FEAT-969 — AgentTalk scoped agent instances (no cross-user lock)
**Spec**: `sdd/specs/agenttalk-scoped-agent-instances.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Modules 1 and 2 (merged: both are additive one-liners in the core `ai-parrot` package and
both feed TASK-6085). M1 carries the tenant in `UserContext`, lets an agent class opt out
(`scoped_instances = False`) and declares the three settings. M2 lets `BotMetadata.get_instance`
build a new instance from the registered factory without returning or replacing the singleton.

> Spec status is `draft` with open questions Q1–Q4. Decomposed with the spec's stated defaults
> (Q3: TTL 1800 s, 8 per user). If Jesús changes Q3 the fallbacks below change; nothing else does.

---

## Scope

**Ladder**: M1 R6 · `UserContext` (`auth/context.py:39`), `AbstractBot` attrs (`bots/abstract.py:291`), `config.getint` (`conf.py:234`) · est. ~12 LOC; M2 R6 · `BotMetadata.get_instance` (`registry/registry.py:110`) · est. ~10 LOC

- `UserContext.tenant: Optional[str] = None` (last field, after `metadata` — keeps every positional call site working).
- `AbstractBot.scoped_instances: bool = True` class attribute.
- `conf.py`: `AGENT_TALK_SCOPED_AGENTS` (getboolean, True), `AGENT_TALK_SCOPED_IDLE_TTL` (getint, 1800),
  `AGENT_TALK_SCOPED_MAX_PER_USER` (getint, 8).
- `BotMetadata.get_instance(self, *args, fresh: bool = False, **kwargs)`: with `fresh=True` skip both singleton
  shortcuts and do NOT store `self._instance`; `fresh` never reaches the factory.
- Create `packages/ai-parrot/tests/unit/registry/test_fresh_instance.py`.

**NOT in scope**: `ScopedBotCache` (TASK-6084); any `BotManager` change (TASK-6085); `AgentRegistry.get_instance`
(it forwards `**kwargs` to the factory — `fresh` must NOT be added there).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/context.py` | MODIFY | `UserContext.tenant` |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `scoped_instances` class attribute |
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | three settings |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `fresh` keyword on `BotMetadata.get_instance` |
| `packages/ai-parrot/tests/unit/registry/test_fresh_instance.py` | CREATE | M2 tests + M1 defaults |

---

## Codebase Contract (Anti-Hallucination)

Verified against `2281a5cb2f` (dev, 2026-12-04; code identical to the spec's `45c9d9de68` at every anchor below).

### Verified Imports
```python
from parrot.auth.context import UserContext                      # verified: auth/context.py:39
from parrot.registry.registry import BotMetadata, RemoteAgentNotInstantiable   # verified: registry.py:63 (exception); BotMetadata in same module
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/auth/context.py
from typing import Any, Dict, Optional, TYPE_CHECKING            # :21
@dataclass(frozen=True)
class UserContext:                                               # :39
    channel: str; user_id: str; display_name: Optional[str] = None; email: Optional[str] = None
    session_id: Optional[str] = None                             # :67
    metadata: Dict[str, Any] = field(default_factory=dict)       # :68

# packages/ai-parrot/src/parrot/bots/abstract.py
    tool_manager = ContextBoundAttribute("_shared_tool_manager")  # :290
    enable_tools = ContextBoundAttribute("_shared_enable_tools")  # :291

# packages/ai-parrot/src/parrot/conf.py
ENABLE_SWAGGER = config.getboolean("ENABLE_SWAGGER", fallback=False)        # :97 (getboolean pattern)
BOT_CLEANUP_TIMEOUT = config.getint("BOT_CLEANUP_TIMEOUT", fallback=20)     # :234

# packages/ai-parrot/src/parrot/registry/registry.py
class RemoteAgentNotInstantiable(...)                             # :63
class BotMetadata:
    singleton: bool = False                                       # :80
    async def get_instance(self, *args, **kwargs) -> AbstractBot:  # :110
        # :117-118 non-LOCAL → raise RemoteAgentNotInstantiable
        # :120 `if self.singleton and self._instance is not None:` (fast path)
        # :123 `async with self._lock:`
        # :125 `if self.singleton and self._instance is not None:` (double-check) — SAME text as :120, 2 occurrences
        # :128 merged_kwargs = {**self.startup_config, **kwargs}
        # :235-236 `if self.singleton:` / `self._instance = instance`
    def get_metadata(self, name: str) -> Optional[BotMetadata]:   # AgentRegistry, :736
```

### Does NOT Exist
- ~~`UserContext.tenant`~~, ~~`AbstractBot.scoped_instances`~~, ~~`BotMetadata.get_instance(fresh=...)`~~ — this task adds them
- ~~`AgentRegistry.get_instance(..., fresh=True)`~~ — never; it forwards kwargs to the factory
- ~~`AbstractBot._init_kwargs`~~ — base class does not capture ctor kwargs

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/auth/context.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/conf.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/registry/registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/registry/test_fresh_instance.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/context.py#UserContext",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#BotMetadata.get_instance",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#RemoteAgentNotInstantiable"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add `tenant` as the LAST dataclass field — *why*: fields with defaults are positional too; appending keeps `UserContext(...)` call sites unchanged (spec AC "no breaking changes").
2. Add `scoped_instances` and the three settings — *why*: G5 opt-out and per-deployment switch.
3. Add `fresh` to `BotMetadata.get_instance` — *why*: G3/AC5, registry-origin scoped builds must not touch the singleton.
4. Write the tests.

### `packages/ai-parrot/src/parrot/auth/context.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    metadata: Dict\[str, Any\] = field(default_factory=dict)' context.py → :68)
# AFTER — insert below the `metadata` field:
    tenant: Optional[str] = None
    """Server-resolved tenant of the user, or None for the global scope. Never client input."""
```
**Why**: the spec anchor was `session_id` (:67); placing it after `metadata` instead avoids shifting `metadata`'s
positional index. Also add `tenant` to the class docstring's Attributes list.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    enable_tools = ContextBoundAttribute("_shared_enable_tools")' abstract.py → :291)
# AFTER — insert below it:
    scoped_instances: bool = True
    """False keeps this agent a single shared instance on AgentTalk (requests are serialized)."""
```

### `packages/ai-parrot/src/parrot/conf.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'BOT_CLEANUP_TIMEOUT = config.getint("BOT_CLEANUP_TIMEOUT", fallback=20)' conf.py → :234)
# AFTER — insert below it:

# AgentTalk scoped agent instances (FEAT-969): one instance per (tenant, agent, user, session).
AGENT_TALK_SCOPED_AGENTS = config.getboolean("AGENT_TALK_SCOPED_AGENTS", fallback=True)
AGENT_TALK_SCOPED_IDLE_TTL = config.getint("AGENT_TALK_SCOPED_IDLE_TTL", fallback=1800)
AGENT_TALK_SCOPED_MAX_PER_USER = config.getint("AGENT_TALK_SCOPED_MAX_PER_USER", fallback=8)
```

### `packages/ai-parrot/src/parrot/registry/registry.py` (MODIFY)
```python
# --- (a) occurrences: 1 (verified: grep -c '    async def get_instance(self, \*args, \*\*kwargs) -> AbstractBot:' → :110)
# REPLACE signature + docstring with the spec skeleton:
    async def get_instance(self, *args, fresh: bool = False, **kwargs) -> AbstractBot:
        """Get or create an instance of the bot.

        With ``fresh=True`` the singleton shortcut is skipped and the built instance is NOT stored in
        ``self._instance``: the caller owns it. ``fresh`` is never forwarded to the factory. Every other
        step (kwargs merge, MCP servers, vector store, ``configure()`` for non-startup agents, lifecycle
        events) is identical. Raises ``RemoteAgentNotInstantiable`` for a non-LOCAL agent and
        ``ValueError`` when the factory fails, as today.
        """

# --- (b) the singleton check appears TWICE (:120 fast path, :125 double-check) — disambiguate by context:
#   :119-121  `# Singleton path` / `if self.singleton and self._instance is not None:` / `return self._instance`
#   :124-126  `# Double-check pattern for singletons` / same if / return
# Change BOTH conditions to:  if not fresh and self.singleton and self._instance is not None:

# --- (c) :235-236  `if self.singleton:` / `self._instance = instance`  → `if self.singleton and not fresh:`
```
**Why**: `fresh` is a named keyword, so it is never inside `kwargs` and cannot reach `merged_kwargs` (:128) — do not
add any pop. The build still runs under `self._lock` (spec §7 gotcha: first requests of one agent build serially).

### `packages/ai-parrot/tests/unit/registry/test_fresh_instance.py` (CREATE)
```python
"""FEAT-969 M1/M2: UserContext.tenant, scoped settings, BotMetadata.get_instance(fresh=True)."""
import pytest

from parrot.auth.context import UserContext
from parrot.registry.registry import BotMetadata, RemoteAgentNotInstantiable

# FILL IN: build a LOCAL BotMetadata with singleton=True and a recording factory, following the
#          construction used by existing tests in packages/ai-parrot/tests/unit/registry/


async def test_fresh_instance_bypasses_and_keeps_singleton(): ...   # FILL IN: new object; _instance unchanged; factory kwargs lack 'fresh'
async def test_fresh_instance_remote_agent_raises(): ...            # FILL IN
def test_user_context_tenant_defaults_none(): ...                   # FILL IN: positional ctor unchanged; tenant None
```

### FILL IN checklist
- [ ] test metadata/factory doubles (no real agent configure)
- [ ] test bodies

---

## Acceptance Criteria

- [ ] `UserContext(...)` and `get_instance(...)` call sites work unchanged
- [ ] `fresh=True` returns a new object, leaves `_instance` untouched, never forwards `fresh`
- [ ] Non-LOCAL agent still raises `RemoteAgentNotInstantiable`
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/registry/test_fresh_instance.py -q`

---

## Test Specification

Spec §4 rows `test_fresh_instance_bypasses_and_keeps_singleton`, `test_fresh_instance_remote_agent_raises`.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug agenttalk-scoped-agent-instances --feature-id FEAT-969`.
2. Verify the contract, implement, validate, commit only listed files.
3. Cross-feature note: FEAT-968 (TASK-6079/6081) also edits `bots/abstract.py` in other regions; rebase on `dev` if it merged first.
4. `parrot sdd task close TASK-6083 agenttalk-scoped-agent-instances verified`; fill the Completion Note.

---

## Completion Note

Implemented as specified: `UserContext.tenant` (last field), `AbstractBot.scoped_instances = True`, three `AGENT_TALK_SCOPED_*` settings, `BotMetadata.get_instance(fresh=)` (both singleton checks + store guard; `fresh` never reaches the factory). 5 tests pass (`test_fresh_instance.py`); ruff clean. No deviations. Test uses `at_startup=True` metadata so `configure()` is skipped.
