# TASK-7048: BotManager crew cache keys match what remove_crew looks for

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7046
**Assigned-to**: unassigned
**Discovered-from**: `issue:ba2ec0bff0af`

---

## Context

Ledger `issue:ba2ec0bff0af` (tech debt, FEAT-1100 codex review; pre-existing). In Redis mode
(`crew_storage_backend != "postgres"`) `BotManager` caches crews in `self._crews` under
`"<tenant>:<name>"` keys, and three things go wrong:

1. **Un-normalized tenant.** `_get_crew_key` (`manager.py:364`) formats the tenant as given. A
   stored definition whose tenant is `''` is cached by `get_crew` (`manager.py:4074`) and
   `load_crews` (`manager.py:4300`) under `":name"`. `remove_crew` normalizes its argument to
   `"global"` first (`manager.py:4119`), looks for `"global:name"`, and its by-id fallback compares
   `def_.tenant == tenant` (`'' == 'global'`), so the crew is never found and `False` is returned.
2. **Id alias.** The crew handler's Redis-mode update (`handlers/crew/handler.py:372-379`) calls
   `add_crew(url_crew_id, ...)`, which caches the crew under `"<tenant>:<crew_id>"`. A later delete
   by name removes only `"<tenant>:<name>"`; `get_crew(crew_id)` still returns the stale entry.
3. **DELETE ignores the result.** In Redis mode the DELETE endpoint (`handler.py:560`) discards
   the value of `remove_crew` and answers "deleted successfully" even when it returned `False`.

Implements spec §3 Module 19.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R6 · reuses `BotManager._normalize_tenant` (verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:361`) · est. 15 LOC

- `_get_crew_key` normalizes the tenant, so every cache key uses `"global"` for an empty tenant.
- The four in-memory tenant comparisons (`get_crew`, `list_crews`, `remove_crew`, `update_crew`)
  compare normalized tenants.
- `remove_crew` (Redis path) drops every cache entry of the removed crew's `crew_id` in that tenant.
- Crew DELETE (Redis mode) answers 404 when `remove_crew` returns `False`.
- Tests for the three cases.

**NOT in scope**:
- The PostgreSQL branch of `remove_crew` (`manager.py:4121-4148`) — unchanged.
- The key the crew handler passes to `add_crew` on update (`handler.py:372`) — unchanged; the
  alias is handled on removal.
- `CrewRedis` / `CrewDefinitionStorage` — they already treat an empty tenant as `"global"`.
- `_a2ui_deeplink_invoker` (TASK-7046).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Normalized crew keys and comparisons; alias purge in `remove_crew` |
| `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py` | MODIFY | Redis-mode DELETE returns 404 on a failed removal |
| `packages/ai-parrot-server/tests/manager/test_crew_cache_keys.py` | CREATE | Manager tests for cases 1 and 2 |
| `packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py` | MODIFY | One DELETE test for case 3 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.manager.manager import BotManager  # verified: packages/ai-parrot-server/tests/manager/test_crew_storage_wiring.py:12
from parrot.handlers.crew.models import AgentDefinition, CrewDefinition  # verified: packages/ai-parrot-server/tests/manager/test_crew_storage_wiring.py:11
from parrot.handlers.crew.handler import CrewHandler  # verified: packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py:13
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/manager/manager.py
class BotManager:
    def __init__(self, enable_database_bots=..., enable_crews=..., enable_registry_bots=..., enable_experts=True,
                 enable_swagger_api=..., crew_storage_backend: Optional[str] = None, crew_migration=None) -> None:  # line 278
    self._crews: Dict[str, Tuple[AgentCrew, CrewDefinition]] = {}  # line 324
    self.crew_redis  # line 332 — CrewRedis() when enable_crews else None
    self.crew_storage_backend  # line 334 — lower-cased; anything but "postgres"/"redis" becomes "redis"
    self.crew_storage  # line 336/347 — CrewDefinitionStorage(self.crew_redis, postgres, migration=...)
    @staticmethod
    def _normalize_tenant(tenant: Optional[str]) -> str:  # line 361 — `return tenant or "global"`
    def _get_crew_key(self, tenant: str, name: str) -> str:  # line 364 — `return f"{tenant}:{name}"` (line 365)
    def _split_crew_key(self, key: str) -> Tuple[str, str]:  # line 367 — already normalizes an empty tenant
    async def add_crew(self, name: str, crew: AgentCrew, crew_def: CrewDefinition) -> None:  # line 3968
    async def get_crew(self, identifier: str, as_new: bool = False, tenant: Optional[str] = None):  # line 4014
        # line 4039: `if cd.crew_id == identifier and cd.tenant == tenant:`
        # line 4063: `crew_def = await storage.load_crew(identifier, tenant)`  (storage = self.crew_storage or self.crew_redis)
        # line 4071: `base_crew = await self._create_crew_from_definition(crew_def)`
        # line 4074: `cache_key = self._get_crew_key(crew_def.tenant, crew_def.name)`
        # a miss returns the tuple (None, None)
    def list_crews(self, tenant: Optional[str] = None):  # line 4092
        # line 4103: `crew_def.name: (crew, crew_def) for _, (crew, crew_def) in self._crews.items() if crew_def.tenant == tenant`
    async def remove_crew(self, identifier: str, tenant: Optional[str] = None) -> bool:  # line 4106
        # Redis path, lines 4150-4181; line 4159: `if def_.crew_id == identifier and def_.tenant == tenant:`
        # line 4165: `if crew_name and crew_def:`; line 4174: `await self.crew_redis.delete_crew(crew_def.name, crew_def.tenant)`
    def update_crew(self, identifier: str, crew: AgentCrew, crew_def: CrewDefinition) -> bool:  # line 4243
        # line 4262: `if def_.crew_id == identifier and def_.tenant == crew_def.tenant:`
    async def _create_crew_from_definition(self, crew_def: CrewDefinition) -> AgentCrew:  # line 4368

# packages/ai-parrot-server/src/parrot/handlers/crew/handler.py — CrewHandler.delete, lines 552-562:
#             else:
#                 crew_data = await self.bot_manager.get_crew(identifier, tenant=tenant)
#                 if not crew_data or crew_data[1] is None:
#                     return self.error(response={"message": f"Crew '{identifier}' not found"}, status=404)
#
#                 await self.bot_manager.remove_crew(identifier, tenant=tenant)
#
#             return self.json_response({"message": f"Crew '{identifier}' deleted successfully"})

# packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py
def _definition(name: str = "crew", crew_id: str = "crew-id") -> CrewDefinition:  # line 17 — tenant="tenant"
def _handler(manager: MagicMock, *, body=None, query=None, crew_id=None):  # line 32
# autouse fixture `_tenant` (line 48) makes resolve_session_tenant return "tenant"

# packages/ai-parrot-server/tests/manager/test_crew_storage_wiring.py:25 — pattern for building a manager in tests:
#     with (patch("parrot.manager.manager.CrewRedis"), patch("parrot.manager.manager.CrewPostgres"),
#           patch("parrot.manager.manager.agent_registry")):
#         manager = BotManager(enable_crews=True, crew_storage_backend="postgres")
#     manager.crew_storage = storage
```

### Does NOT Exist
- ~~`BotManager._crew_aliases`~~ / ~~`BotManager._crews_by_id`~~ — there is one dict, `_crews`; do not add an index
- ~~`BotManager.invalidate_crew()`~~ — no such method; removal is `remove_crew`
- ~~`CrewDefinition.tenant_id`~~ — the field is `tenant`
- ~~`fakeredis`~~ — not installed; the tests use `MagicMock` / `AsyncMock` storage doubles

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/manager/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/crew/handler.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/manager/test_crew_cache_keys.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._get_crew_key",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_crew",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.list_crews",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.remove_crew",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.update_crew",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/handler.py#CrewHandler.delete"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `remove_crew` still passes the definition's own stored tenant to `crew_redis.delete_crew`
  (line 4174): do not normalize that argument.
- Do not touch the PostgreSQL branch of `remove_crew`.
- Line numbers above are from before TASK-7046 edits `manager.py` near line 2095; TASK-7046 adds
  about 25 lines there, so the crew code moves down. Locate every edit by its anchor text.
- `_get_crew_key` is only called inside `manager.py` (verified: `grep -rn "_get_crew_key" packages/ai-parrot-server/src packages/ai-parrot-server/tests` shows no other file).

### References in Codebase
- `packages/ai-parrot-server/src/parrot/manager/manager.py:367` — `_split_crew_key` already maps an empty tenant to the default
- `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py:133` — storage side uses `tenant or "global"`

---

## Implementation Blueprint

### Steps (in order)
1. Normalize the key and the four comparisons in `manager.py` — *why*: case 1; the cache key and the lookups must agree on what an empty tenant is.
2. Add the alias purge in `remove_crew` — *why*: case 2.
3. Use the result of `remove_crew` in `CrewHandler.delete` — *why*: case 3.
4. Write the tests, run the Validation Commands and `ruff check` on the four files.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '        return f"{tenant}:{name}"' packages/ai-parrot-server/src/parrot/manager/manager.py)
# REPLACE (verified: manager.py:365) with:
        return f"{self._normalize_tenant(tenant)}:{name}"

# occurrences: 1 (verified: grep -c -F 'if cd.crew_id == identifier and cd.tenant == tenant:' .../manager.py)  — get_crew, manager.py:4039
                if cd.crew_id == identifier and self._normalize_tenant(cd.tenant) == tenant:

# occurrences: 1 (verified: grep -c -F 'for _, (crew, crew_def) in self._crews.items() if crew_def.tenant == tenant' .../manager.py)  — list_crews, manager.py:4103
# REPLACE the dict comprehension (lines 4102-4104) with:
        return {
            crew_def.name: (crew, crew_def)
            for _, (crew, crew_def) in self._crews.items()
            if self._normalize_tenant(crew_def.tenant) == tenant
        }

# occurrences: 1 (verified: grep -c -F 'if def_.crew_id == identifier and def_.tenant == tenant:' .../manager.py)  — remove_crew, manager.py:4159
                if def_.crew_id == identifier and self._normalize_tenant(def_.tenant) == tenant:

# occurrences: 1 (verified: grep -c -F 'if def_.crew_id == identifier and def_.tenant == crew_def.tenant:' .../manager.py)  — update_crew, manager.py:4262
            if def_.crew_id == identifier and self._normalize_tenant(def_.tenant) == self._normalize_tenant(
                crew_def.tenant
            ):

# occurrences: 1 (verified: grep -c -F '        if crew_name and crew_def:' .../manager.py)
# AFTER — insert below `        if crew_name and crew_def:` (verified: manager.py:4165), as the first statements of that block:
            # A Redis-mode update by id caches the crew under "<tenant>:<crew_id>" as well: drop every
            # entry of this crew, or get_crew(crew_id) keeps returning it.
            for key, (_, def_) in list(self._crews.items()):
                if def_.crew_id == crew_def.crew_id and self._normalize_tenant(def_.tenant) == tenant:
                    del self._crews[key]
```
**Why**: one normalization point fixes every writer of the cache (`get_crew`, `load_crews`,
`persist_crew_update`, `update_crew`, `sync_crews`) at once. The purge runs only after the crew was
resolved, so an unknown identifier still returns `False` and changes nothing.

### `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '                await self.bot_manager.remove_crew(identifier, tenant=tenant)' packages/ai-parrot-server/src/parrot/handlers/crew/handler.py)
# REPLACE that line (verified: handler.py:560) with:
                if not await self.bot_manager.remove_crew(identifier, tenant=tenant):
                    return self.error(response={"message": f"Crew '{identifier}' not found"}, status=404)
```
**Why**: the PostgreSQL branch six lines above already answers 404 on `False`; Redis mode now does the same.

### `packages/ai-parrot-server/tests/manager/test_crew_cache_keys.py` (CREATE)
```python
"""FEAT-1106 regression tests: BotManager crew cache keys in Redis mode (issue:ba2ec0bff0af)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from parrot.handlers.crew.models import AgentDefinition, CrewDefinition
from parrot.manager.manager import BotManager


def _definition(name: str = "crew", crew_id: str = "crew-id", tenant: str = "tenant") -> CrewDefinition:
    """Build a minimal definition; ``model_copy`` sets the tenant without validating it."""
    base = CrewDefinition(name=name, crew_id=crew_id, tenant="tenant", agents=[AgentDefinition(agent_id="agent")])
    return base.model_copy(update={"tenant": tenant})


def _manager() -> BotManager:
    """Build a Redis-mode manager whose storage and Redis client are doubles."""
    with (
        patch("parrot.manager.manager.CrewRedis"),
        patch("parrot.manager.manager.CrewPostgres"),
        patch("parrot.manager.manager.agent_registry"),
    ):
        manager = BotManager(enable_crews=True, crew_storage_backend="redis")
    manager.crew_redis = MagicMock()
    manager.crew_redis.delete_crew = AsyncMock(return_value=True)
    manager.crew_storage = MagicMock()
    manager.crew_storage.load_crew = AsyncMock(return_value=None)
    manager.crew_storage.load_crew_by_id = AsyncMock(return_value=None)
    manager._create_crew_from_definition = AsyncMock(return_value=MagicMock())
    return manager


@pytest.mark.asyncio
@pytest.mark.parametrize("identifier", ["crew", "crew-id"])
async def test_empty_tenant_crew_is_cached_and_removed(identifier: str) -> None:
    """A stored crew with tenant '' is cached under the global key and removed by name or id."""
    manager = _manager()
    stored = _definition(tenant="")
    manager.crew_storage.load_crew = AsyncMock(return_value=stored)
    # FILL IN: await manager.get_crew("crew"); assert list(manager._crews) == ["global:crew"];
    #   assert await manager.remove_crew(identifier) is True; assert manager._crews == {};
    #   manager.crew_redis.delete_crew.assert_awaited_once_with("crew", "") — bounded by AC26


@pytest.mark.asyncio
async def test_remove_by_name_drops_the_id_alias() -> None:
    """A crew also cached under '<tenant>:<crew_id>' leaves no entry after a delete by name."""
    manager = _manager()
    stored = _definition()
    # FILL IN: seed manager._crews["tenant:crew"] and manager._crews["tenant:crew-id"] with (MagicMock(), stored);
    #   assert await manager.remove_crew("crew", "tenant") is True; assert manager._crews == {};
    #   assert await manager.get_crew("crew-id", tenant="tenant") == (None, None) — bounded by AC27


@pytest.mark.asyncio
async def test_unknown_crew_changes_nothing() -> None:
    """remove_crew of an unknown identifier returns False and keeps other tenants' entries."""
    manager = _manager()
    other = _definition(tenant="other")
    manager._crews["other:crew"] = (MagicMock(), other)
    # FILL IN: assert await manager.remove_crew("crew", "tenant") is False;
    #   assert list(manager._crews) == ["other:crew"]; manager.crew_redis.delete_crew.assert_not_awaited() — bounded by AC26


def test_list_crews_includes_empty_tenant_under_global() -> None:
    """list_crews('global') returns a crew whose stored tenant is ''."""
    manager = _manager()
    # FILL IN: seed manager._crews["global:crew"] with a definition of tenant "";
    #   assert set(manager.list_crews("global")) == {"crew"} — bounded by AC26
```
**Why this shape**: it mirrors `_manager` of `test_crew_storage_wiring.py` with the Redis backend.
If `BotManager(...)` in Redis mode needs one more patch to construct (check the constructor,
`manager.py:332-351`), add it to the `with` block; do not change production code for the test.

### `packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'async def test_identity_conflict_is_409() -> None:' packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py)
# BEFORE — insert above the `@pytest.mark.asyncio` decorator of `async def test_identity_conflict_is_409() -> None:` (test_crew_storage_errors.py:87-88):
@pytest.mark.asyncio
@pytest.mark.parametrize(("removed", "expected"), [(True, 200), (False, 404)])
async def test_redis_delete_reports_a_failed_removal(removed: bool, expected: int) -> None:
    """Redis mode: DELETE answers 404 when the manager removed nothing."""
    manager = MagicMock(crew_storage_backend="redis")
    manager.get_crew = AsyncMock(return_value=(MagicMock(), _definition()))
    manager.remove_crew = AsyncMock(return_value=removed)
    handler = _handler(manager, query={"name": "crew"})

    response = await CrewHandler.delete(handler)

    assert response.status == expected
    manager.remove_crew.assert_awaited_once_with("crew", tenant="tenant")
```
**Why**: it pins the handler contract independently of the manager fix.

### FILL IN checklist
- [ ] `test_crew_cache_keys.py::test_empty_tenant_crew_is_cached_and_removed` — body; bounded by AC26
- [ ] `test_crew_cache_keys.py::test_remove_by_name_drops_the_id_alias` — body; bounded by AC27
- [ ] `test_crew_cache_keys.py::test_unknown_crew_changes_nothing` — body; bounded by AC26
- [ ] `test_crew_cache_keys.py::test_list_crews_includes_empty_tenant_under_global` — body; bounded by AC26

---

## Acceptance Criteria

Covers: AC26, AC27, AC28

- [ ] A crew whose stored tenant is `''` is cached under `"global:<name>"` and `remove_crew` (by name or id, no tenant) returns `True`
- [ ] After `remove_crew`, `_crews` holds no entry with the removed crew's `crew_id` in that tenant
- [ ] Redis-mode crew DELETE answers 404 when `remove_crew` returns `False`, 200 when it returns `True`
- [ ] `ruff check` is clean on the four files

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/manager/test_crew_cache_keys.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py -q`
- `pytest packages/ai-parrot-server/tests/manager/test_crew_storage_wiring.py -q`

---

## Test Specification

The new file and the new handler test above. `test_crew_storage_wiring.py` (PostgreSQL mode) must
pass unchanged: it proves the key normalization did not alter that branch.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7046 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
   (both tasks edit `manager.py`)
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7048 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
