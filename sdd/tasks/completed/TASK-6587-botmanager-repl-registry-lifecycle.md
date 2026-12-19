# TASK-6587: BotManager REPL registry ownership and HTTP session end

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6585, TASK-6586
**Assigned-to**: unassigned

---

## Context

Spec §2 **B** (one registry per application loop), §2 **New Public Interfaces** (HTTP session-end hook), §3 **Module 4**,
Integration Points rows **BotManager**, AC2/AC4/AC5/AC7. `ReplPoolRegistry` (TASK-6585) needs an owner with the
application lifetime: BotManager binds it at both app setup paths, registers `agent`-scoped agents (TASK-6586 resolved
their scope and config), drains generations on reload/removal, shuts it down on cleanup even with zero bots, and
invalidates matching sessions when Navigator's `api_logout` succeeds.

---

## Scope

**Ladder**: M4 · R7 · reuses `_cleanup_all_bots` at `packages/ai-parrot-server/src/parrot/manager/manager.py:2075` · est. ~80 of M4's 180 LOC

- Bind ONE `ReplPoolRegistry` per application at both setup paths — `setup()` (:2676) and `setup_registry_only()` (:3456)
  — before app startup: keep it as `self._repl_registry` and publish it as `app["repl_pool_registry"]` (TASK-6588 reads that
  key). Import it lazily (registry imports pull in the worker stack).
- Register stable agents at startup (after bots load, in `on_startup` :3680 and the registry-only startup) and on
  registration (`add_agent` :1560 is synchronous: schedule a tracked task). Only `PandasAgent` instances whose
  `_repl_pool_scope == "agent"` register, with their `_repl_worker_config`, under their stable logical agent ID; a
  register refusal (incompatible / no isolation) leaves the agent on A and is logged. Scoped bots borrow their base
  registration (`lease_scoped_bot` :1363) — never register a user-scoped instance; scoped eviction never owns registry shutdown.
- `remove_agent()` (:1565, synchronous): fence the agent immediately and track an async `registry.retire(agent)` drain.
  `reload_agent()` (:1073): after a SUCCESSFUL rebuild drain the old generation (in-flight work kept up to the drain
  deadline) and register the new one; a failed reload leaves the old generation serving.
- `_cleanup_all_bots()`: shut the registry down BEFORE the `if not self._bots:` early return (:2085), preserving the
  scoped-entry and catalog cleanup.
- `invalidate_repl_session(*, tenant, principal, login)`: trusted session invalidation for logout, expiry or revocation
  producers; never accepts raw client identity; process-local (spec: deployments needing cross-process revocation keep A).
- `_repl_session_end(request, handler)`: aiohttp middleware registered before app freeze (both setup paths) that acts only
  on the named `api_logout` route: capture the trusted identity (tenant via `resolve_request_tenant`, principal via
  `resolve_user_id`, login = the server-side session identity) BEFORE the handler lets storage forget it, await the
  handler, and on success (2xx — Navigator answers 202) await `invalidate_repl_session`. Re-raise handler errors unchanged
  (preserve auth errors). Schedule invalidation at a known trusted expiry deadline when the session exposes one and cancel
  it on renewal; otherwise silent expiry is covered by explicit invalidation plus idle TTL (spec Known Shortcuts).

**NOT in scope**: building per-request keys / access revisions (TASK-6588); registry internals (TASK-6585); metrics (TASK-6589).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Registry binding, registration, drain on reload/removal/cleanup, invalidation API, logout middleware |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | App ownership and session-end tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, Awaitable, Callable, Dict, Type, Optional, Tuple, List, TYPE_CHECKING   # manager.py:8
import asyncio                                                     # manager.py:16
from aiohttp import web                                            # manager.py:18
from parrot.tools.repl_worker.registry import ReplPoolRegistry     # created by TASK-6585 — import lazily
from parrot.auth.session_identity import resolve_user_id           # verified: auth/session_identity.py:92 (used by handlers/agent.py:73)
from ..handlers.scope import resolve_request_tenant                # verified: ai-parrot-server handlers/scope.py:186 (agent.py:54 imports it)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/manager/manager.py
class BotManager:                                                         # :263
    def __init__(self, ...):                                              # :273  (self._scoped = self._new_scoped_cache() at :310)
    async def reload_agent(self, name: str) -> ReloadResult:              # :1073 (rebuild succeeded → swap at :1116-1120)
    async def _cleanup_scoped_entries(self, entries: list[ScopedBotEntry]) -> None:   # :1344
    async def lease_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> ScopedBotEntry | None:  # :1363
    async def release_scoped_bot(self, entry: ScopedBotEntry) -> None:    # :1409
    def add_agent(self, agent: AbstractBot) -> None:                      # :1560
    def remove_agent(self, agent: AbstractBot) -> None:                   # :1565
    async def _cleanup_all_bots(self, app: web.Application) -> None:      # :2075 (early return at :2085)
    def setup(self, ...):                                                 # :2676 (on_startup :2725, on_cleanup _cleanup_all_bots :2729)
    def setup_registry_only(self, app: web.Application, *, import_modules: bool = False, ...):   # :3456 (on_cleanup :3495)
    async def on_startup(self, app: web.Application) -> None:             # :3680
# Navigator (installed): navigator_auth/auth.py:330-337 api_logout → storage.forgot(...) then 202;
#   route registered with name="api_logout" (auth.py:677). Verify the host route name on deployment (spec §6).
# test anchor: test_scoped_bot_lifecycle.py:714 async def test_reload_retires_scoped_instances(stub_bot_factory):
```

### Does NOT Exist
- ~~`BotManager.invalidate_repl_session`~~, ~~`BotManager._repl_session_end`~~ — D4 query empty; created here
- ~~a navigator-session logout/expiry callback~~ — none found in the installed packages (spec §8); use the named route
- ~~`app["repl_pool_registry"]`~~ — created here; ~~cross-replica invalidation~~ — out of scope (spec Known Shortcuts)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/manager/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.reload_agent",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.add_agent",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.remove_agent",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._cleanup_all_bots",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.setup",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.setup_registry_only",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.on_startup"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- aiohttp freezes `app.middlewares` at startup: append the middleware during setup, never in `on_startup`.
- `web.middleware` cannot decorate a bound method in place — register a decorated closure that delegates to
  `self._repl_session_end(request, handler)`.
- Never accept tenant/principal/login from the request body or query; the trusted sources are the ones listed above.
- A tracked drain task must be joined by `_cleanup_all_bots` (no orphaned tasks at shutdown).

---

## Implementation Blueprint

### Steps (in order)
1. Bind the registry at both setup paths + middleware registration — *why*: "Bind at both app setup paths".
2. Registration at startup / `add_agent` — *why*: AC2 one compatible logical pool per agent.
3. Drain on `remove_agent` / successful `reload_agent` — *why*: replacement generations stay serving.
4. Registry shutdown in `_cleanup_all_bots` before the early return — *why*: registry-only apps have zero bots.
5. `invalidate_repl_session` + `_repl_session_end` — *why*: AC5 "Explicit HTTP session end destroys workers immediately".
6. Tests.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        if not self._bots:' manager.py) — :2085 ; BEFORE — insert above that line
        registry = getattr(self, "_repl_registry", None)
        if registry is not None:
            # FILL IN: join tracked drain tasks, then await registry.shutdown(); log (never raise) a failure so bot
            #          cleanup still runs — bounded by AC6 "Owner shutdown leaves zero owned pools, tasks and executors"
            pass
```
```python
# occurrences: 1 (verified: grep -Fc '    async def _cleanup_all_bots(self, app: web.Application) -> None:' manager.py) — :2075 ; BEFORE — insert above
    async def invalidate_repl_session(self, *, tenant: str, principal: str, login: str) -> None:
        """Invalidate a trusted session on logout, expiry or revocation. Never accept raw client identity."""
        registry = getattr(self, "_repl_registry", None)
        if registry is None:
            return
        await registry.invalidate(tenant, principal, login)

    async def _repl_session_end(
        self, request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
    ) -> web.StreamResponse:
        """Capture trusted identity before logout and await invalidation on success. Preserve auth errors."""
        route = request.match_info.route
        if getattr(route, "name", None) != "api_logout":
            return await handler(request)
        # FILL IN: capture tenant (resolve_request_tenant), principal (resolve_user_id), login (server-side session
        #          identity) BEFORE calling the handler; response = await handler(request) (errors propagate unchanged);
        #          on 200 <= status < 300 and a complete identity await self.invalidate_repl_session(...) — bounded by spec §2
        return await handler(request)
```
```python
# occurrences: 1 each (verified: grep -Fc) — '        self.app.on_cleanup.append(self._cleanup_all_bots)' :2729 and
#                                            '        app.on_cleanup.append(self._cleanup_all_bots)' :3495
# AFTER each — bind the registry and register the middleware for that setup path
        # FILL IN: self._repl_registry = ReplPoolRegistry(); app["repl_pool_registry"] = self._repl_registry;
        #          app.middlewares.append(<web.middleware closure delegating to self._repl_session_end>)
# add_agent (:1560) / remove_agent (:1565) / reload_agent (:1073) / on_startup (:3680): FILL IN registration and drains
```

### `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'async def test_reload_retires_scoped_instances(stub_bot_factory):' test_scoped_bot_lifecycle.py) — :714
# AFTER — add tests at module end
async def test_concurrent_first_registration_registers_once(stub_bot_factory): ...     # FILL IN
async def test_user_instance_eviction_never_shuts_the_registry(stub_bot_factory): ...  # FILL IN
async def test_remove_agent_fences_and_drains(stub_bot_factory): ...                   # FILL IN
async def test_failed_reload_keeps_old_generation_serving(stub_bot_factory): ...       # FILL IN
async def test_registry_only_app_with_no_bots_drains_on_cleanup(): ...                 # FILL IN
async def test_logout_success_invalidates_failure_does_not(): ...                      # FILL IN: spoofed body identity ignored
```

### FILL IN checklist
- [ ] binding + middleware at both setup paths
- [ ] registration (startup, add_agent), scoped borrowing
- [ ] drains (remove, successful reload) and registry shutdown in cleanup
- [ ] `_repl_session_end` identity capture + invalidation on success
- [ ] six tests

---

## Acceptance Criteria

- [ ] Each app (full and registry-only) owns exactly one registry, published as `app["repl_pool_registry"]`, shut down on cleanup even with zero bots.
- [ ] Only `agent`-scoped PandasAgents register; concurrent first registration registers once; scoped instances borrow the base registration.
- [ ] Removal fences immediately and drains asynchronously; a failed reload leaves the old generation serving.
- [ ] A successful `api_logout` invalidates all matching assignments; a failed logout does not; client-supplied identity is ignored.
- [ ] Existing scoped-lifecycle tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

---

## Test Specification

Concurrent first registration, user-instance eviction, removal, replacement, registry-only and full app shutdown
(spec §4 Integration "App ownership"); logout success/failure, spoofed IDs (spec §4 Unit "Identity and lifecycle").

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6585`, `TASK-6586` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6587 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6587
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 3451df42d4d0c2a0efc9cb0c253e30ce66378672
- Closed at (UTC): 2026-12-19T11:21:42+00:00
- Fix commits: 3451df42d4d0c2a0efc9cb0c253e30ce66378672

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 428.5s · Tokens: n/a |
