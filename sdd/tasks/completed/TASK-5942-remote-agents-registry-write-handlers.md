# TASK-5942: Remote agents through the registry write handlers

**Feature**: FEAT-948 — Remote agents through the registry write handlers
**Spec**: `sdd/specs/fixgroup-d7f4c82be866.spec.md`
**Discovered-from**: `issue:62b48021d9ff`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Ledger issue `issue:62b48021d9ff` (major bug, from TASK-4750 / FEAT-746). The YAML-writer half is already
fixed on `dev` (`defa729a42`). The remaining half: three server write paths register a remote
(`kind` a2a/squawk) `BotConfig` as if it were local. Each calls `AgentRegistry.create_agent_factory()`,
which raises `RemoteAgentNotInstantiable` for remote configs, only logs a warning, and leaves the runtime
registry stale or empty while answering with a success status. This task implements spec §3 Modules M1
and M2 (both are R2 reuse of `AgentRegistry.register_remote`).

---

## Scope

**Ladder**: M1 R2 · reuses `AgentRegistry.register_remote` (registry.py:1582) + `_put_registry` branch (bots.py:936) · est. ~25 LOC; M2 R2 · reuses `register_remote` + `AgentKind` export (parrot/registry/__init__.py:2) · est. ~30 LOC

- In `ChatbotHandler._post_registry` (bots.py), add a remote branch right after the YAML overwrite.
  Call `registry.register_remote(config)`, set the returned metadata's `file_path` to the YAML path,
  drop any instance BotManager hosts under that name, and return 200 with `kind`. If registration raises,
  return 500 carrying `file_path`. Never call `create_agent_factory`/`get_instance` for remote kinds.
- In `ChatbotHandler._put_registry` (bots.py), make the remote entry record the YAML path as `file_path`
  (one line).
- In `BotConfigHandler.put` (config_handler.py), add a remote branch after the Redis insert:
  `register_remote(config)`, `file_path = Path("redis")`, 201 with `kind`; 500 if registration raises.
- In `BotConfigHandler.patch` (config_handler.py), inside `if meta:`, add a remote branch:
  `register_remote(updated_config)`, keep `meta.file_path`; 500 if re-registration raises.
- Add `AgentKind` to config_handler.py's `from ..registry import (...)` block.
- Write the tests listed in the Test Specification.

**NOT in scope**: the YAML writer (already fixed); `BotConfigHandler.post` (never touches the runtime
registry); `handlers/studio/agents/_mixin.py`; `manager/studio_builder.py`; `BotConfigHandler.delete` not
calling `unregister()`; any new `AgentRegistry` helper method; local-kind behaviour of any path.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/bots.py` | MODIFY | remote branch in `_post_registry`; `file_path` in `_put_registry` |
| `packages/ai-parrot-server/src/parrot/handlers/config_handler.py` | MODIFY | `AgentKind` import; remote branch in `put` and `patch` |
| `packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py` | MODIFY | add `test_put_registry_remote_records_yaml_path` |
| `packages/ai-parrot-server/tests/handlers/test_post_registry_remote_kind.py` | CREATE | `_post_registry` remote tests |
| `packages/ai-parrot-server/tests/handlers/test_config_handler_remote_kind.py` | CREATE | `BotConfigHandler` put/patch/delete remote tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.registry import AgentKind, AgentRegistry, BotConfig, BotMetadata, RemoteAgentNotInstantiable  # verified: packages/ai-parrot/src/parrot/registry/__init__.py:2
from parrot.handlers.bots import ChatbotHandler  # verified: packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py:10
from parrot.handlers.config_handler import BotConfigHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/config_handler.py:31
# inside bots.py methods — the existing pattern at bots.py:936:
from ..registry.registry import AgentKind
# config_handler.py import block (lines 23-28) today:
# from ..registry import (
#     AgentRegistry,
#     BotConfig,
#     BotConfigStorage,
#     BotMetadata
# )
from pathlib import Path  # already imported: config_handler.py:16
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/registry/registry.py
class AgentKind(str, Enum):  # line 55 — LOCAL="local", A2A="a2a", SQUAWK="squawk" (58-60)
class BotMetadata:  # line 68 — has file_path: Path, kind, endpoint, contract_categories, bot_config
    async def get_instance(self, *args, **kwargs) -> AbstractBot:  # line 110; raises RemoteAgentNotInstantiable for kind != LOCAL
class BotConfig(BaseModel):  # line 270
    kind: AgentKind = AgentKind.LOCAL  # line 300
    endpoint: Optional[str] = None  # line 301
    contract_categories: List[str]  # line 302
class AgentRegistry:
    def create_agent_factory(self, config: BotConfig) -> AgentFactory:  # line 944; raises RemoteAgentNotInstantiable for kind != LOCAL
    def register_remote(self, config: BotConfig) -> BotMetadata:  # line 1582
        # stores BotMetadata(factory=None, module_path="", file_path=Path("remote"), bot_config=config,
        # kind, endpoint, contract_categories, roost) in self._registered_agents[config.name],
        # mirrors Roost with replace=True, returns the metadata; raises ValueError for a LOCAL config
    def get_metadata(self, name: str) -> Optional[BotMetadata]
    def create_agent_definition(self, config: BotConfig, category: str = "general") -> Path  # writes agents/<category>/<name>.yaml
    def load_agent_definition_file(self, yaml_file: Path) -> bool  # sets remote.file_path = yaml_file (line 1136)

# packages/ai-parrot-server/src/parrot/handlers/bots.py
class ChatbotHandler(_PBACHandlerMixin, AbstractModel):  # line 386
    async def _put_registry(self, payload: dict):  # line 917; remote branch 936-961; register_remote call 942
    async def _post_registry(self, name: str, payload: dict):  # line 1091
        # 1093 registry = self._registry; meta = registry.get_metadata(name)
        # builds config from meta.bot_config.model_dump(mode="json") + payload (1097-1108)
        # 1113-1116 file_path = registry.create_agent_definition(config, category=category)
        # 1118 "# Update runtime registry" — create_agent_factory + BotMetadata(...) (1119-1134)
        # 1138 "# Re-register into BotManager" — manager.remove_bot(name); registry.get_instance(name) ...
        # 1154 return self.json_response({"message": ..., "name", "file_path", "source": "registry"})
    # self attributes used: self._registry, self._manager, self.logger, self.json_response(body, status=200), self.error(response=..., status=...)

# packages/ai-parrot-server/src/parrot/handlers/config_handler.py
class BotConfigHandler(BaseView):  # line 31
    registry  # property → self.request.app["bot_manager"].registry
    storage   # property → self.request.app["bot_config_storage"]
    def _agent_name_from_request(self) -> Optional[str]
    async def put(self) -> web.Response:  # line 256 — json → BotConfig(**data) → await self.storage.insert(config, registered_agents=self.registry._registered_agents) → line 295 runtime registration → 201
    async def delete(self) -> web.Response:  # line 325 — refuses if meta and str(meta.file_path) != "redis"; await self.storage.delete(name); pops _registered_agents
    async def patch(self) -> web.Response:  # line 366 — existing = await self.storage.get(name); merge; BotConfig(**merged); await self.storage.save(updated_config); line 435 meta = self.registry._registered_agents.get(agent_name); if meta: (438) refresh factory
```

### Does NOT Exist
- ~~`AgentRegistry.register_config()`~~ / ~~`AgentRegistry.register_any()`~~: there is no kind-dispatching
  register helper. Do not add one (spec Non-Goal, Deferred).
- ~~`ChatbotHandler._post_registry_remote()`~~: the branch lives inline in `_post_registry`.
- ~~`BotMetadata.update_from_config()`~~: no in-place refresh. Call `register_remote` again.
- ~~an existing `BotConfigHandler` test file~~: none under `packages/*/tests`. Create
  `test_config_handler_remote_kind.py`.
- ~~`register_remote(config, file_path=...)`~~: it takes only `config`. Set `.file_path` on the returned
  metadata.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/bots.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/config_handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_post_registry_remote_kind.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_config_handler_remote_kind.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.register_remote",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.create_agent_factory",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentKind",
    "sym:packages/ai-parrot-server/src/parrot/handlers/bots.py#ChatbotHandler._put_registry",
    "sym:packages/ai-parrot-server/src/parrot/handlers/bots.py#ChatbotHandler._post_registry",
    "sym:packages/ai-parrot-server/src/parrot/handlers/config_handler.py#BotConfigHandler.put",
    "sym:packages/ai-parrot-server/src/parrot/handlers/config_handler.py#BotConfigHandler.patch",
    "sym:packages/ai-parrot-server/src/parrot/handlers/config_handler.py#BotConfigHandler.delete"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
```python
# bots.py:936-961 — ChatbotHandler._put_registry, the branch to mirror
from ..registry.registry import AgentKind

if config.kind != AgentKind.LOCAL:
    # Remote (a2a / squawk) entries have no factory and are never instantiated
    # locally: register the protocol endpoint only; BotManager cannot host them.
    try:
        registry.register_remote(config)
    except Exception as exc:
        self.logger.warning(f"YAML written but remote registration failed: {exc}")
        return self.error(
            response={
                "message": f"Agent definition written but remote registration failed: {exc}",
                "file_path": str(file_path),
            },
            status=500,
        )
    return self.json_response({...,"kind": config.kind.value, ...}, status=201)
```

### Key Constraints
- Local-kind code paths stay byte-for-byte unchanged (spec AC8).
- `file_path` matters: `BotConfigHandler.delete` refuses entries whose `str(meta.file_path) != "redis"`,
  and `register_remote` hard-codes `Path("remote")`. Always overwrite it after the call.
- Use `self.logger.warning(...)`, never `print`. Line length is 120 (black).

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/bots.py:936` — pattern to follow
- `packages/ai-parrot/src/parrot/registry/registry.py:1134` — `load_agent_definition_file` remote branch (sets `file_path`)
- `packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py` — test style (unbound call with a `SimpleNamespace` self)

---

## Implementation Blueprint

### Steps (in order)
1. Edit `_put_registry`: replace `registry.register_remote(config)` with
   `registry.register_remote(config).file_path = file_path`. *Why*: a reload of the YAML sets that path
   (registry.py:1136), and the runtime entry should equal the reloaded one (spec G3).
2. Edit `_post_registry`: insert the remote branch immediately **above** `# Update runtime registry`.
   *Why*: the YAML is already written there, and everything after is local-only (factory, `BotMetadata(...)`,
   `get_instance`).
3. Edit config_handler.py: add `AgentKind` to the `from ..registry import (` block. *Why*: `AgentKind` is
   exported by `parrot.registry` (`__init__.py:2`), and this file already imports from there.
4. Edit `BotConfigHandler.put`: insert the remote branch immediately above
   `# Register in runtime registry so it's immediately usable`. *Why*: the Redis insert has succeeded
   there, and the following block is local-only.
5. Edit `BotConfigHandler.patch`: inside `if meta:`, insert the remote branch immediately above
   `# Refresh the factory with updated config`. *Why*: the local refresh is the only thing in that block,
   and a remote config must skip it.
6. Write the tests, then run the Validation Commands and `ruff check` on the two source files.

### `packages/ai-parrot-server/src/parrot/handlers/bots.py` (MODIFY, site 1 — `_put_registry`)
```python
# occurrences: 1 (verified: grep -c '                registry.register_remote(config)' packages/ai-parrot-server/src/parrot/handlers/bots.py)
# REPLACE the line `                registry.register_remote(config)` (verified: bots.py:942) with:
                registry.register_remote(config).file_path = file_path
```
**Why**: one line keeps `_put_registry` consistent with a YAML reload. Nothing else in that branch changes.

### `packages/ai-parrot-server/src/parrot/handlers/bots.py` (MODIFY, site 2 — `_post_registry`)
```python
# occurrences: 1 (verified: grep -c '        # Update runtime registry' packages/ai-parrot-server/src/parrot/handlers/bots.py
#   — counts 1 in bots.py; the config_handler.py line "# Update runtime registry if registered" is a different file)
# BEFORE — insert above `        # Update runtime registry` (verified: bots.py:1118)
        from ..registry.registry import AgentKind

        if config.kind != AgentKind.LOCAL:
            # Remote (a2a / squawk) entries have no factory and are never instantiated locally:
            # re-register the protocol endpoint (replaces the old entry and its Roost mirror).
            try:
                registry.register_remote(config).file_path = file_path
            except Exception as exc:
                self.logger.warning(f"YAML updated but remote re-registration failed: {exc}")
                return self.error(
                    response={
                        "message": f"Agent definition updated but remote registration failed: {exc}",
                        "file_path": str(file_path),
                    },
                    status=500,
                )
            manager = self._manager
            if manager:
                # FILL IN: drop any instance hosted under `name` (a local→remote switch must stop serving
                #   the old local bot) — reuse the existing idiom `try: manager.remove_bot(name)
                #   except (KeyError, Exception): pass`; never call add_bot/get_instance (spec G1)
            return self.json_response(
                {
                    "message": f"Remote agent '{name}' updated in registry",
                    "name": name,
                    "kind": config.kind.value,
                    "file_path": str(file_path),
                    "source": "registry",
                }
            )

```
**Why**: this mirrors `_put_registry`'s branch (status 200 instead of 201 because it is an update), so
remote updates no longer fall into the factory and instantiation code that raises and is only logged.

### `packages/ai-parrot-server/src/parrot/handlers/config_handler.py` (MODIFY, site 1 — import)
```python
# occurrences: 1 (verified: grep -c 'from ..registry import (' packages/ai-parrot-server/src/parrot/handlers/config_handler.py)
# REPLACE the import block at config_handler.py:23-28 with:
from ..registry import (
    AgentKind,
    AgentRegistry,
    BotConfig,
    BotConfigStorage,
    BotMetadata
)
```
**Why**: the remote branches compare against `AgentKind.LOCAL`.

### `packages/ai-parrot-server/src/parrot/handlers/config_handler.py` (MODIFY, site 2 — `put`)
```python
# occurrences: 1 (verified: grep -c "        # Register in runtime registry so it's immediately usable" packages/ai-parrot-server/src/parrot/handlers/config_handler.py)
# BEFORE — insert above `        # Register in runtime registry so it's immediately usable` (verified: config_handler.py:295)
        if config.kind != AgentKind.LOCAL:
            # Remote (a2a / squawk): no factory; register the protocol endpoint. file_path stays
            # "redis" so DELETE (which refuses non-redis entries) still accepts it.
            try:
                self.registry.register_remote(config).file_path = Path("redis")
            except Exception as exc:
                # FILL IN: self.logger.warning(...) naming the agent, then return self.error(response={"message":
                #   f"Agent '{config.name}' saved to Redis but remote registration failed: {exc}"}, status=500)
                #   — bounded by spec G2 / AC5 (never a silent 201)
            return self.json_response(
                {
                    "message": f"Remote agent '{config.name}' created",
                    "name": config.name,
                    "kind": config.kind.value,
                },
                status=201,
            )

```
**Why**: today a remote PUT is saved to Redis and then silently missing from the runtime registry.

### `packages/ai-parrot-server/src/parrot/handlers/config_handler.py` (MODIFY, site 3 — `patch`)
```python
# occurrences: 1 (verified: grep -c '            # Refresh the factory with updated config' packages/ai-parrot-server/src/parrot/handlers/config_handler.py)
# BEFORE — insert above `            # Refresh the factory with updated config` (verified: config_handler.py:438), i.e. first
#   statement inside `if meta:`; the existing local `try:` block below it must move under an `else:`
#   (or the remote branch must return) — FILL IN which, bounded by: local behaviour unchanged (AC8)
            if updated_config.kind != AgentKind.LOCAL:
                try:
                    self.registry.register_remote(updated_config).file_path = meta.file_path
                except Exception as exc:
                    # FILL IN: self.logger.warning(...), then return self.error(response={"message":
                    #   f"Redis updated but remote re-registration failed: {exc}"}, status=500) — spec AC6
```
**Why**: keeping `meta.file_path` preserves the entry's origin, which is `redis` for anything PUT
through this handler, so DELETE keeps working.

### `packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_put_registry_reports_failed_remote_registration(tmp_path) -> None:' packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py)
# APPEND at end of file (after `test_put_registry_reports_failed_remote_registration`, verified: line 37):
@pytest.mark.asyncio
async def test_put_registry_remote_records_yaml_path(tmp_path) -> None:
    """The remote entry's file_path is the YAML the handler wrote, as a reload would set it."""
    # FILL IN: same fake as test_put_registry_registers_remote_agent; assert
    #   registry.get_metadata("hr").file_path == Path(body["file_path"]) and that path exists
```

### `packages/ai-parrot-server/tests/handlers/test_post_registry_remote_kind.py` (CREATE)
```python
"""ChatbotHandler._post_registry re-registers remote (squawk/a2a) agents without a local factory."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.handlers.bots import ChatbotHandler
from parrot.registry import AgentKind, AgentRegistry, BotConfig


def _fake(registry: AgentRegistry, responses: list, manager=None) -> SimpleNamespace:
    return SimpleNamespace(
        _registry=registry,
        _manager=manager,
        logger=logging.getLogger("test"),
        json_response=lambda body, status=200: responses.append((body, status)) or body,
        error=lambda response, status: responses.append((response, status)) or response,
    )


class _Manager:
    """Records BotManager calls; add_bot must never be reached for a remote entry."""

    def __init__(self) -> None:
        self.removed: list[str] = []
        self.added: list[object] = []

    def remove_bot(self, name: str) -> None:
        self.removed.append(name)

    def add_bot(self, bot: object) -> None:
        self.added.append(bot)


@pytest.mark.asyncio
async def test_post_registry_refreshes_remote_entry(tmp_path) -> None:
    """New endpoint/categories land in the runtime entry; file_path is the YAML; 200 with kind."""
    registry = AgentRegistry(agents_dir=tmp_path)
    registry.register_remote(BotConfig(name="hr", kind="squawk", endpoint="squawk://old:7470"))
    # FILL IN: call ChatbotHandler._post_registry(fake, "hr", {"endpoint": "squawk://new:7470",
    #   "contract_categories": ["hr.reports"]}); assert status 200, body["kind"] == "squawk",
    #   meta.kind == AgentKind.SQUAWK, meta.endpoint/contract_categories updated,
    #   meta.file_path == Path(body["file_path"]) — AC1, AC3


@pytest.mark.asyncio
async def test_post_registry_reports_failed_remote_registration(tmp_path) -> None:
    """register_remote raising → 500 carrying file_path, never a false 200."""
    # FILL IN: register the entry, then monkeypatch registry.register_remote to raise (as
    #   test_put_registry_reports_failed_remote_registration does); assert status 500 and "file_path" in body — AC2


@pytest.mark.asyncio
async def test_post_registry_local_to_remote_drops_hosted_instance(tmp_path) -> None:
    """With a BotManager attached, the remote branch removes the hosted name and never adds a bot."""
    # FILL IN: _Manager(); update a remote entry; assert manager.removed == ["hr"] and manager.added == [] — G1
```

### `packages/ai-parrot-server/tests/handlers/test_config_handler_remote_kind.py` (CREATE)
```python
"""BotConfigHandler put/patch register remote (squawk/a2a) agents via register_remote."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from parrot.handlers.config_handler import BotConfigHandler
from parrot.registry import AgentKind, AgentRegistry, BotConfig


class _Storage:
    """In-memory stand-in for BotConfigStorage (Redis)."""

    def __init__(self) -> None:
        self.items: dict[str, BotConfig] = {}

    async def insert(self, config: BotConfig, registered_agents=None) -> None:
        self.items[config.name] = config

    async def get(self, name: str):
        return self.items.get(name)

    async def save(self, config: BotConfig) -> None:
        self.items[config.name] = config

    async def delete(self, name: str) -> bool:
        return self.items.pop(name, None) is not None


def _fake(registry: AgentRegistry, storage: _Storage, body: dict, responses: list, name: str | None = None):
    async def _json() -> dict:
        return body

    return SimpleNamespace(
        registry=registry,
        storage=storage,
        request=SimpleNamespace(json=_json),
        logger=logging.getLogger("test"),
        _agent_name_from_request=lambda: name,
        json_response=lambda body, status=200: responses.append((body, status)) or body,
        error=lambda response, status: responses.append((response, status)) or response,
    )


@pytest.mark.asyncio
async def test_config_put_registers_remote_agent(tmp_path) -> None:
    """Remote PUT → 201 with kind; runtime entry is remote with file_path 'redis'."""
    # FILL IN: await BotConfigHandler.put(fake) with {"name": "hr", "kind": "a2a", "endpoint": "http://hr:8080"};
    #   assert 201, body["kind"] == "a2a", meta.kind == AgentKind.A2A, str(meta.file_path) == "redis" — AC4


@pytest.mark.asyncio
async def test_config_put_reports_failed_remote_registration(tmp_path) -> None:
    """register_remote raising → 500."""
    # FILL IN — AC5


@pytest.mark.asyncio
async def test_config_patch_refreshes_remote_entry(tmp_path) -> None:
    """PATCH endpoint on a registered remote entry → endpoint updated, file_path kept."""
    # FILL IN: PUT first, then await BotConfigHandler.patch(fake_with_name("hr"), {"endpoint": "http://hr2:8080"});
    #   assert meta.endpoint == "http://hr2:8080" and str(meta.file_path) == "redis" — AC6


@pytest.mark.asyncio
async def test_config_delete_accepts_remote_redis_entry(tmp_path) -> None:
    """A remote agent PUT through this handler can be deleted (file_path guard holds)."""
    # FILL IN: PUT, then BotConfigHandler.delete(fake_with_name("hr")); assert not refused and the entry is gone — G3
```
**Why**: the handler is called unbound with a `SimpleNamespace` self, as the existing remote-kind test
does. That avoids an aiohttp app and Redis, and `registry`/`storage` (properties on the real class) become
plain attributes on the fake. Read `BotConfigHandler.delete` (config_handler.py:325) for the exact
attributes it touches before writing the delete test.

### FILL IN checklist
- [ ] `bots.py::_post_registry` — BotManager removal idiom; bounded by G1 (no add_bot/get_instance)
- [ ] `config_handler.py::put` — failure log + 500; bounded by G2/AC5
- [ ] `config_handler.py::patch` — failure log + 500, and the else/return structure; bounded by AC6/AC8
- [ ] test bodies in the three test files; bounded by AC1–AC6

---

## Acceptance Criteria

- [ ] AC1: `_post_registry` with a remote payload returns 200 with `kind`; runtime metadata has the new
      endpoint and contract_categories; no factory or instantiation warning.
- [ ] AC2: `_post_registry` returns 500 (with `file_path`) when `register_remote` raises.
- [ ] AC3: remote entries created or updated through `_put_registry`/`_post_registry` record the YAML path.
- [ ] AC4: `BotConfigHandler.put` remote → 201; runtime entry is remote with `file_path == Path("redis")`.
- [ ] AC5: `BotConfigHandler.put` → 500 when `register_remote` raises.
- [ ] AC6: `BotConfigHandler.patch` refreshes a registered remote entry, keeps `file_path`, and returns 500
      if re-registration raises.
- [ ] AC7: all Validation Commands pass; `ruff check` is clean on the two source files.
- [ ] AC8: local-kind behaviour of all four paths is unchanged; no symbol, file or dependency beyond this
      task's Files table.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_post_registry_remote_kind.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_config_handler_remote_kind.py -q`
- `pytest packages/ai-parrot/tests/registry/test_remote_kind.py -q`

---

## Test Specification

See the three test-file blocks in the Implementation Blueprint: eight tests in total, mapped to AC1–AC6
and G1/G3.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `base_branch`
   (`parrot sdd worktree ensure --slug fixgroup-d7f4c82be866 --feature-id FEAT-948`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies**: none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/fixgroup-d7f4c82be866.json` → `"in-progress"`
6. **Implement** from the Blueprint, completing every `# FILL IN:`
7. **Verify** with the Validation Commands
   (`PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src` inside the worktree)
8. **Commit the code**, staging only the files listed above
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5942 fixgroup-d7f4c82be866 verified` (from the worktree)
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: Claude Opus 5.5 — `/sdd-fix fixgroup:d7f4c82be866` (`agent:sdd-fix:f97076db`)
**Date**: 2026-12-03
**Notes**: Implemented in `fd90e9a874`. `ChatbotHandler._post_registry` branches on
`config.kind != AgentKind.LOCAL` after the YAML overwrite: it calls `register_remote(config)`, sets
`file_path` to the YAML path, removes any BotManager-hosted instance of the name, and returns 200 with
`kind`. If registration fails it returns 500 with `file_path`. `_put_registry` now records the YAML path
too. `BotConfigHandler.put` registers remote configs with `file_path = Path("redis")` (201 with `kind`,
500 on failure). `BotConfigHandler.patch` re-registers a registered remote entry, keeping its
`file_path`, using an `if meta and remote / elif meta` split so the local branch is byte-identical.
Ten new tests across the three handler test files; all 19 contract tests pass (`PYTHONPATH` = worktree
`ai-parrot-server/src:ai-parrot/src`). Seven of the new tests fail against the pre-fix handlers (checked
by stashing the two source files). Merge-tier selector: 371 passed. `ruff check` is clean on all five
files.

**Deviations from spec**: one drive-by in a listed file: `config_handler.py:_get_list` loop variable
`name` → `_name`, fixing a pre-existing ruff B007 that is already on `origin/dev`, so the file passes the
lint gate (AC7). `name` is not used after the loop. `config_handler.py` was not black-clean before this
change either; it was not reformatted, so the diff stays minimal.

