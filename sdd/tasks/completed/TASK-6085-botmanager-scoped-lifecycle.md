# TASK-6085: BotManager scoped lifecycle — lease, build, release, sweep, reload, shutdown

**Feature**: FEAT-969 — AgentTalk scoped agent instances (no cross-user lock)
**Spec**: `sdd/specs/agenttalk-scoped-agent-instances.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6083, TASK-6084
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4 and §2 "How a scoped instance is built" / "Lifetime". `BotManager` owns a
`ScopedBotCache` (TASK-6084), builds scoped instances in the fixed order (clone_for_user override →
registry `get_instance(fresh=True)` (TASK-6083) → database row), leases and releases them, and hooks
the existing sweep, reload and shutdown paths.

> Spec status `draft`; decomposed with its stated defaults (Q1 keep per-instance lock, Q2 no class opts out,
> Q3 TTL 1800 / 8 per user, Q4 anonymous → shared path).

---

## Scope

**Ladder**: M4 R7 · `_rebuild_database_agent` (`manager.py:1196`), `cleanup_bot_instance` (`:224`), `_attach_durable_memory` (`:3326`) · est. ~120 LOC

- `ScopedBotBuildError(Exception)` in `manager.py`.
- `BotManager.__init__`: create `self._scoped = ScopedBotCache(idle_ttl=AGENT_TALK_SCOPED_IDLE_TTL, max_per_user=AGENT_TALK_SCOPED_MAX_PER_USER)`
  and `self._scoped_unbuildable_warned: set[str] = set()`.
- `lease_scoped_bot(base, user_context)`, `release_scoped_bot(entry)`, `_build_scoped_bot(base, user_context)` per skeleton.
- Hooks: `reload_agent` → `retire_agent(name)` after the swap, clean returned entries; `_cleanup_expired_bots` → clean
  `reclaimable()` each pass; `_cleanup_all_bots` → clean `all_entries()` (BEFORE its `if not self._bots: return`).
- Every scoped cleanup uses `cleanup_bot_instance(bot, label=...)` — never `_safe_cleanup`.
- Create `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`.

**NOT in scope**: the AgentTalk handler (TASK-6086); `get_bot(new=True)` and `_rebuild_registry_agent` (must NOT be used); user bots; Studio.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | 3 methods, 1 exception, 3 hook sites, cache in `__init__` |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | CREATE | M4 tests |

---

## Codebase Contract (Anti-Hallucination)

Verified against `2281a5cb2f`.

### Verified Imports
```python
from .scoped import BotScope, ScopedBotCache, ScopedBotEntry, ScopedBotLimitError   # TASK-6084 (manager/scoped.py; sibling import pattern verified: studio_runtime.py:31)
from parrot.auth.context import UserContext                                         # verified: auth/context.py:39 (+ tenant from TASK-6083)
# add to the existing `from ..conf import (` block (verified: manager.py:114):
#   AGENT_TALK_SCOPED_AGENTS, AGENT_TALK_SCOPED_IDLE_TTL, AGENT_TALK_SCOPED_MAX_PER_USER   (TASK-6083)
from ..bots.abstract import AbstractBot                                             # verified: manager.py:36
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/manager/manager.py
async def cleanup_bot_instance(bot: "AbstractBot", *, label: str) -> bool:         # :224 — never raises
class BotManager:                                                                  # :243
    def __init__(self, ...):                                                       # :253 ; self._cleaned_up set at :288
    _bots: Dict[str, AbstractBot]                                                  # :283
    registry: AgentRegistry                                                        # :293
    def remove_bot(self, name: str) -> None:                                       # :1034
    async def reload_agent(self, name: str) -> ReloadResult:                       # :1044
        # :1087 old_instance = self._bots.pop(name, None)  / :1088 self._bots[name] = new_instance (swap point)
    async def _rebuild_database_agent(self, name: str) -> AbstractBot:             # :1196 — builds, configured, NOT installed; raises AgentReloadError
    async def get_user_bot(self, request, chatbot_id) -> Optional[AbstractBot]:    # :1273 (anchor for placing new methods above it)
    async def _cleanup_all_bots(self, app: web.Application) -> None:               # :1861 — early `if not self._bots: return` at :1869
    async def _safe_cleanup(self, name: str, bot: AbstractBot) -> bool:            # :1890 — name-keyed guard; DO NOT use for scoped
    async def _cleanup_expired_bots(self) -> None:                                 # :2886 — loop every 300 s
        # :2918 `# Sweep expired ephemeral bots (FEAT-149).`
    def _attach_durable_memory(self, bot: "AbstractBot") -> None:                  # :3326

# packages/ai-parrot/src/parrot/registry/registry.py
class AgentRegistry:
    def get_metadata(self, name: str) -> Optional[BotMetadata]:                    # :736
class BotMetadata:
    async def get_instance(self, *args, fresh: bool = False, **kwargs)             # :110 — `fresh` from TASK-6083
    # LOCAL check: metadata.kind == AgentKind.LOCAL (registry.py:117)

# packages/ai-parrot/src/parrot/bots/abstract.py
    scoped_instances: bool = True                                                  # TASK-6083
    async def post_login(self, user_context) -> None:                              # :5584 (no-op default)
    async def clone_for_user(self, user_context) -> "AbstractBot":                 # :5606 — raises NotImplementedError
# override check: type(base).clone_for_user is not AbstractBot.clone_for_user
```

### Does NOT Exist
- ~~`BotManager.lease_scoped_bot`~~, ~~`release_scoped_bot`~~, ~~`_build_scoped_bot`~~, ~~`ScopedBotBuildError`~~ — this task adds them
- ~~`BotManager.get_scoped_bot`~~ — never existed
- ~~`BotManager.get_bot(name, new=True)` as a scoped builder~~ — installs into `_bots`; forbidden here
- ~~`BotManager._rebuild_registry_agent` as a scoped builder~~ — re-reads disk and swaps the registry entry; forbidden
- ~~`AgentRegistry.get_instance(name, fresh=True)`~~ — forwards kwargs to the factory; call `metadata.get_instance(fresh=True)` directly
- ~~storing scoped instances in `_bots`, `_bot_expiration` or `_cleaned_up`~~ — all name-keyed; never

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/manager/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#cleanup_bot_instance",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.reload_agent",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._rebuild_database_agent",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._cleanup_all_bots",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._cleanup_expired_bots",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._attach_durable_memory",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.get_metadata",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.clone_for_user",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.post_login"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Imports + `ScopedBotBuildError` + cache in `__init__` — *why*: one cache per manager.
2. `_build_scoped_bot` — *why*: §2 build order; failure cleans the half-built instance.
3. `lease_scoped_bot` / `release_scoped_bot` — *why*: single-flight per scope, eviction cleaned, 429/503 signalled by exceptions.
4. Three hook sites — *why*: G4/G6 (AC6, AC11, AC12).
5. Tests.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)
```python
# --- (a) module level, right above `class BotManager:` (verified: manager.py:243, 1 occurrence)
class ScopedBotBuildError(Exception):
    """A scoped instance could not be built for a rebuildable agent."""

# --- (b) in __init__, AFTER `self._cleaned_up: set[str] = set()  # Idempotency guard for _safe_cleanup` (manager.py:288)
        # FEAT-969: per-(tenant, agent, user, session) AgentTalk instances; never stored in _bots / _cleaned_up.
        self._scoped = ScopedBotCache(
            idle_ttl=AGENT_TALK_SCOPED_IDLE_TTL, max_per_user=AGENT_TALK_SCOPED_MAX_PER_USER
        )
        self._scoped_unbuildable_warned: set[str] = set()

# --- (c) occurrences: 1 (verified: grep -c '    async def get_user_bot(' manager.py → :1273)
# BEFORE — insert above `    async def get_user_bot(`:
    async def lease_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> ScopedBotEntry | None:
        """<spec §3 M4 docstring, verbatim>"""
        if not AGENT_TALK_SCOPED_AGENTS or not getattr(base, "scoped_instances", True) or not user_context.user_id:
            return None
        scope = BotScope(base.name, user_context.tenant, user_context.user_id, user_context.session_id)
        entry = self._scoped.lease(scope)
        if entry is not None:
            return entry
        pending = self._scoped.pending(scope)
        if pending is not None:
            # FILL IN: await asyncio.shield(pending); then lease again (the installer holds one lease for ITSELF,
            #          the waiter needs its own) — bounded by test_concurrent_first_requests_build_once
            ...
        future, evicted = self._scoped.reserve(scope)  # may raise ScopedBotLimitError → propagates (429)
        for old in evicted:
            await cleanup_bot_instance(old.bot, label=f"{old.scope.agent}[scoped]")
        try:
            bot = await self._build_scoped_bot(base, user_context)
        except BaseException as exc:
            self._scoped.fail(scope, exc)
            raise
        if bot is None:
            # FILL IN: fail the reservation with a sentinel so waiters fall back too; return None (shared path)
            ...
        return self._scoped.install(scope, bot)

    async def release_scoped_bot(self, entry: ScopedBotEntry) -> None:
        """Release one lease; clean the instance when it was retired and this was its last lease. Never raises."""
        try:
            if self._scoped.release(entry):
                await cleanup_bot_instance(entry.bot, label=f"{entry.scope.agent}[scoped]")
        except Exception:  # noqa: BLE001 — release must never raise into a finally block
            self.logger.exception("BotManager: releasing scoped instance of '%s' failed", entry.scope.agent)

    async def _build_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot | None:
        """<spec §3 M4 docstring, verbatim>"""
        bot = await self._construct_scoped_bot(base, user_context)
        if bot is None:
            return None
        try:
            if bot.name != base.name:
                raise ScopedBotBuildError(f"scoped instance of '{base.name}' is named '{bot.name}'")
            # FILL IN: configure(self.app) when not bot._configured (verified: abstract.py:460; registry builds may already be configured)
            #          ; set bot._tenant_id = user_context.tenant when not None;
            #          self._attach_durable_memory(bot); await bot.post_login(user_context) tolerating NotImplementedError
        except ScopedBotBuildError:
            await cleanup_bot_instance(bot, label=f"{base.name}[scoped]")
            raise
        except Exception as exc:
            await cleanup_bot_instance(bot, label=f"{base.name}[scoped]")
            raise ScopedBotBuildError(f"scoped build of '{base.name}' failed") from exc
        return bot

    async def _construct_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot | None:
        """First-match construction of spec §2: clone_for_user override → registry fresh → database row → None."""
        # FILL IN:
        #   1. type(base).clone_for_user is not AbstractBot.clone_for_user → await base.clone_for_user(user_context)
        #   2. meta = self.registry.get_metadata(base.name); LOCAL meta → await meta.get_instance(fresh=True)
        #   3. base.name in self._bots (no registry meta) → await self._rebuild_database_agent(base.name)
        #   4. else: warn ONCE per name (self._scoped_unbuildable_warned) at WARNING; return None
        #   Wrap 1–3 so a construction exception becomes ScopedBotBuildError (no instance to clean yet).
```
**Why**: `_construct_scoped_bot` is a private split of `_build_scoped_bot` to keep both under the CC ≤ 10 / ≤ 60-line
budget; it adds no public symbol. Errors are mapped to `ScopedBotBuildError` so the handler answers 503 and never falls
back to the shared bot (AC10).

```python
# --- (d) reload hook — occurrences: 1 (verified: grep -c '        old_instance = self._bots.pop(name, None)' → :1087)
# AFTER the swap block (after `self._botdef[name] = type(new_instance)`, :1090):
        for entry in self._scoped.retire_agent(name):
            await cleanup_bot_instance(entry.bot, label=f"{name}[scoped]")

# --- (e) sweep hook — occurrences: 1 (verified: grep -c '                # Sweep expired ephemeral bots (FEAT-149).' → :2918)
# BEFORE that comment line, same indentation:
                for entry in self._scoped.reclaimable():
                    await cleanup_bot_instance(entry.bot, label=f"{entry.scope.agent}[scoped]")

# --- (f) shutdown hook — occurrences: 1 (verified: grep -c '    async def _cleanup_all_bots(self, app: web.Application) -> None:' → :1861)
# As the FIRST statement after the docstring (before `if not self._bots:`):
        scoped = self._scoped.all_entries()
        if scoped:
            await asyncio.gather(*(cleanup_bot_instance(e.bot, label=f"{e.scope.agent}[scoped]") for e in scoped))
```

### `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (CREATE)
```python
"""FEAT-969 M4: BotManager scoped lifecycle."""
import asyncio

import pytest

from parrot.auth.context import UserContext
from parrot.manager.manager import BotManager, ScopedBotBuildError


@pytest.fixture
def stub_bot_factory():
    """Returns a factory of minimal AbstractBot doubles that record configure/post_login/cleanup calls."""
    # FILL IN: follow the BotManager construction used by test_agent_mount_wiring.py / test_build_database_bot_tools.py
    #          in this directory (no DB, no network)


async def test_build_order_clone_override_first(): ...                 # FILL IN
async def test_build_registry_origin_uses_fresh_instance(): ...        # FILL IN
async def test_build_database_origin(): ...                            # FILL IN
async def test_unbuildable_agent_returns_none_and_warns_once(caplog): ...  # FILL IN
async def test_build_failure_cleans_instance_and_raises(): ...         # FILL IN
async def test_scoped_instance_gets_tenant_and_post_login(): ...       # FILL IN
async def test_concurrent_first_requests_build_once(): ...             # FILL IN: asyncio.Event-gated factory
async def test_reload_retires_scoped_instances(): ...                  # FILL IN
async def test_shutdown_cleans_scoped_instances(): ...                 # FILL IN
async def test_opt_out_class_and_setting_use_shared_path(monkeypatch): ...  # FILL IN: patch the module-level setting name
```

### FILL IN checklist
- [ ] pending-build await + second lease; `None`-build sentinel for waiters
- [ ] configure check (verify the real attribute), `_tenant_id`, durable memory, `post_login`
- [ ] `_construct_scoped_bot` order + warn-once
- [ ] all test bodies; doubles must not hand-set attributes production never sets (ARCH Rule 6 spirit: build real objects where cheap)

---

## Acceptance Criteria

- [ ] AC5: registry and database origins scoped; `_bots` entry and registry singleton untouched
- [ ] AC6/AC12: sweep cleans idle unleased; shutdown cleans every scoped instance
- [ ] AC11: after `reload_agent(name)` the next lease builds anew; old entry cleaned on its last release
- [ ] AC9 (manager half): opt-out class / setting off / empty `user_id` / unbuildable → `None`
- [ ] Concurrent first leases of one scope build once
- [ ] `ruff check` clean; every new function ≤ 60 lines, CC ≤ 10

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

---

## Test Specification

Spec §4 Module 4 rows (see CREATE block).

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug agenttalk-scoped-agent-instances --feature-id FEAT-969`.
2. TASK-6083 and TASK-6084 must be `done`.
3. Verify, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6085 agenttalk-scoped-agent-instances verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint: `ScopedBotBuildError`, `lease_scoped_bot`, `release_scoped_bot`, `_build_scoped_bot`, `_construct_scoped_bot`, hooks in `reload_agent`, `_cleanup_expired_bots`, `_cleanup_all_bots`. 15 tests pass; test_reload_agent / agent_mount_wiring / dataplane_guard / build_database_bot_tools still pass.

Deviations (small, all within manager.py):
- `_scoped` is a lazy property+setter (backed by `__dict__['_scoped_cache']`, also assigned in `__init__`) because ~20 existing test modules build `BotManager.__new__(BotManager)` without `__init__`; a plain attribute broke 4 `test_reload_agent` tests via the reload hook.
- Internal `_ScopedUnbuildable` sentinel exception for waiters of a `None` build; a cancelled build is reported to waiters as `ScopedBotBuildError`.
- Evicted-instance cleanup runs inside the try so a failure there releases the reservation.
- Added `from ..registry.registry import AgentKind` (needed for the LOCAL check).
- `bot._tenant_id` is set via plain assignment; no AbstractBot attribute of that name is declared (only read via getattr by mixins) — ESCALATE (minor): consider declaring it on AbstractBot.
