---
type: feature
base_branch: dev
projects: [ai-parrot-server, ai-parrot]
tags: [registry, remote-agents, handlers, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Remote agents through the registry write handlers

**Feature ID**: FEAT-948
**Date**: 2026-12-03
**Author**: Claude (`/sdd-fix fixgroup:d7f4c82be866`, `agent:sdd-fix:f97076db`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

> Ledger issue `issue:62b48021d9ff` (major bug, discovered from TASK-4750 / FEAT-746).

### Problem Statement

TASK-4750 (FEAT-746) gave `BotConfig` a `kind` (`local` | `a2a` | `squawk`), an `endpoint` and
`contract_categories`. A remote config has no `class_name`/`module`, and the registry never instantiates
one: it gets a factory-less `BotMetadata` from `AgentRegistry.register_remote()`. Both
`create_agent_factory()` and `get_instance()` raise `RemoteAgentNotInstantiable` for it.

The issue had two halves. **The first is already fixed on `dev`**: commit `defa729a42` taught the YAML
writer (`AgentRegistry.create_agent_definition`) to write `kind`/`endpoint`/`contract_categories`, and
`test_remote_definition_round_trips_through_yaml` covers it.

The second half asked for a review of the other `BotConfig` consumers that assume `module`/`class_name`
are set. Three server write paths still treat a remote config as a local one:

1. `ChatbotHandler._post_registry` (`handlers/bots.py`) updates a registry agent. It overwrites the YAML
   and then calls `create_agent_factory()`, which raises. That is logged as a warning, and the runtime
   entry keeps the **old** endpoint, contract categories and Roost capability mirror. Next it calls
   `registry.get_instance()`, which raises too and is logged too. It still answers
   `200 "updated in registry"`, so the caller sees a success while the running registry routes to the
   stale endpoint until restart.
2. `BotConfigHandler.put` (`handlers/config_handler.py`) inserts a Redis-backed config. A remote config is
   saved to Redis but never reaches the runtime registry (factory refused, warning, `201`).
3. `BotConfigHandler.patch` updates a Redis-backed config. A registered remote entry stays stale
   (factory refused, warning, `200`).

`handlers/studio/agents/_mixin.py`, also named by the issue, already reads `class_name`/`module` through
`getattr` fallbacks. It needs no change.

### Goals
- G1: after any of the three write paths succeeds for a remote config, the runtime registry holds a remote
  `BotMetadata` (kind, endpoint, contract_categories, Roost mirror) built from the **new** config. Nothing
  tries to build a local factory or instance for it.
- G2: a failed remote registration on any of these paths returns an error status (500) that says the
  persisted copy was written. It is never a silent success.
- G3: the `file_path` of a remote runtime entry matches what a reload would produce: the YAML path for
  registry/YAML agents (as `load_agent_definition_file` sets it), and `redis` for Redis-backed agents, so
  `BotConfigHandler.delete` still accepts them.

### Non-Goals (explicitly out of scope)
- The YAML writer and its round-trip test: already fixed by `defa729a42`. Not touched.
- `BotConfigHandler.post` (full replace). It never touches the runtime registry for any kind (local
  included), so it does not have this bug. Not changed.
- `handlers/studio/agents/_mixin.py`: already safe (getattr fallbacks).
- `parrot/manager/studio_builder.py`: builds Studio snapshots, not registry `BotConfig`s of remote kind.
- `BotConfigHandler.delete` pops the runtime entry without calling `AgentRegistry.unregister()`, so the
  Roost mirror of a deleted remote agent may linger. That is pre-existing and affects any kind.
- Deferred: a shared "register this config, local or remote" helper on `AgentRegistry`. It would be worth
  building if a fourth write path appears. Three call sites with a two-line branch do not justify a new
  public method.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:dffa480018627cc33b243daf370bff9c6e05ecca6c27ec10da11e5f05eddde27 evaluation_digest=sha256:f9dc14570e0e48aaed7ab719f8ee21bed112be9c070c687d700a1eb4c2a61315 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`_put_registry` (bots.py:936–961) already branches on `config.kind != AgentKind.LOCAL` and calls
`registry.register_remote(config)`, returning 500 if that fails. The fix applies that same branch to the
three remaining write paths, so a remote config skips the factory, the `BotMetadata(...)` construction and
the BotManager instantiation:

- `_post_registry`: after the YAML overwrite, a remote config is re-registered with `register_remote`, and
  its `file_path` is set to the YAML path that was just written. Any instance BotManager still hosts under
  that name is removed, so a local→remote switch stops serving the old local bot (the removal this code
  already did, kept). The response is `200` with `kind`. A failure returns `500` with the YAML path.
- `_put_registry`: one-line alignment so its remote entry also records the YAML `file_path` (G3).
- `BotConfigHandler.put`: after the Redis insert, a remote config is registered with `register_remote`,
  `file_path = Path("redis")`, and the response is `201` with `kind`. A failure returns `500`, "saved to
  Redis but remote registration failed".
- `BotConfigHandler.patch`: when the agent is registered and the merged config is remote, it is
  re-registered with `register_remote`, keeping the existing `meta.file_path`. A failure returns `500`.
  The local branch is unchanged.

`register_remote` replaces any previous entry of that name and mirrors Roost capabilities with
`replace=True`, so a kind switch in either direction leaves no stale entry.

### Component Diagram
```
ChatbotHandler._put_registry ─┐
ChatbotHandler._post_registry ┼─ kind != local ──→ AgentRegistry.register_remote(config)
BotConfigHandler.put ─────────┤                       └─→ _mirror_roost(replace=True)
BotConfigHandler.patch ───────┘
                 └─ kind == local ──→ create_agent_factory + BotMetadata(...)   (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AgentRegistry.register_remote` | uses | builds and stores the remote `BotMetadata`; returns it |
| `AgentKind` | uses | the branch condition |
| `BotConfigHandler.delete` | constrained by | refuses entries whose `str(meta.file_path) != "redis"` |

### Data Models
No new models. `BotMetadata.file_path` (a `Path`) is the only field written after `register_remote`
returns.

### New Public Interfaces
None. Only handler method bodies change, and responses gain a `kind` key on the remote branch.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: remote branch in `ChatbotHandler` registry writes | R2 | `AgentRegistry.register_remote` — verified: `packages/ai-parrot/src/parrot/registry/registry.py:1582`; branch pattern `_put_registry` — verified: `packages/ai-parrot-server/src/parrot/handlers/bots.py:936` | G1, G2, G3, AC1–AC3 | one `if` block in `_post_registry`, one line in `_put_registry` | ~25 |
| M2: remote branch in `BotConfigHandler` put/patch | R2 | `AgentRegistry.register_remote` — verified: `registry.py:1582`; `AgentKind` export — verified: `packages/ai-parrot/src/parrot/registry/__init__.py:2` | G1, G2, G3, AC4–AC6 | one `if` block in `put`, one in `patch`, one import name | ~30 |

Totals: 2 modules — reuse 2 · stdlib/platform 0 · dependency 0 · single change 0 · new 0 · deferred 1 · est. new LOC ~55

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not
  here goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | mirror bots.py:936–961; status codes 200/500; `file_path` = YAML path | — |
| M2 | yes | same branch; status codes 201/200/500; `file_path` = `Path("redis")` on put, `meta.file_path` on patch | — |

### Module 1: Remote branch in `ChatbotHandler` registry writes
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/bots.py`
- **Responsibility**: `_post_registry` re-registers a remote config with `register_remote`, without a
  factory or instance. `_put_registry` records the YAML path on its remote entry.
- **Depends on**: existing `AgentRegistry.register_remote`
- **Interface Skeleton** *(bodies belong to the task blueprint)*:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/bots.py  (modifies bots.py:917 and bots.py:1091)
  class ChatbotHandler(_PBACHandlerMixin, AbstractModel):  # verified: bots.py:386
      async def _put_registry(self, payload: dict):  # verified: bots.py:917
          """Unchanged contract. The remote entry's file_path is now the YAML path just written."""

      async def _post_registry(self, name: str, payload: dict):  # verified: bots.py:1091
          """Update a registry-backed agent via YAML overwrite.

          Remote kinds (a2a / squawk): after the YAML write, call registry.register_remote(config) and set
          the returned metadata's file_path to the YAML path. Drop any instance BotManager hosts under
          `name`. Never call create_agent_factory or get_instance. Returns 200 with name/kind/file_path/
          source="registry". If register_remote raises, returns 500 whose body says the definition was
          written and carries file_path. Local kinds: unchanged.
          """
  ```

### Module 2: Remote branch in `BotConfigHandler` put / patch
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/config_handler.py`
- **Responsibility**: `put` and `patch` register or refresh a remote config with `register_remote` and keep
  `file_path` at `redis`.
- **Depends on**: existing `AgentRegistry.register_remote`, `AgentKind`
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/config_handler.py  (modifies :23, :256, :366)
  from ..registry import (AgentKind, AgentRegistry, BotConfig, BotConfigStorage, BotMetadata)  # AgentKind verified: parrot/registry/__init__.py:2

  class BotConfigHandler(BaseView):  # verified: config_handler.py:31
      async def put(self) -> web.Response:  # verified: config_handler.py:256
          """Insert a new agent config into Redis and register in runtime.

          Remote kinds: after the Redis insert, register_remote(config) with file_path=Path("redis").
          Returns 201 with name/kind. If registration raises, returns 500 ("saved to Redis but remote
          registration failed"). Local kinds: unchanged.
          """

      async def patch(self) -> web.Response:  # verified: config_handler.py:366
          """Partially update fields on an existing agent config.

          When the agent is registered and the merged config is remote: register_remote(updated_config),
          keeping the previous meta.file_path. If that raises, returns 500 ("Redis updated but remote
          re-registration failed"). Local kinds: unchanged.
          """
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_post_registry_refreshes_remote_entry` | M1 | Remote entry updated with a new endpoint/categories → 200 + `kind`; metadata carries the new endpoint and categories; `file_path` is the YAML path; no factory, no `get_instance`, BotManager `add_bot` never called |
| `test_post_registry_reports_failed_remote_registration` | M1 | `register_remote` raises → 500 carrying `file_path` |
| `test_post_registry_local_to_remote_drops_hosted_instance` | M1 | BotManager fake records `remove_bot(name)` on the remote branch |
| `test_put_registry_remote_records_yaml_path` | M1 | `_put_registry` remote entry's `file_path` equals the written YAML path |
| `test_config_put_registers_remote_agent` | M2 | Remote PUT → 201 + `kind`; metadata is remote with `str(file_path) == "redis"` |
| `test_config_put_reports_failed_remote_registration` | M2 | `register_remote` raises → 500 |
| `test_config_patch_refreshes_remote_entry` | M2 | PATCH endpoint on a registered remote entry → metadata endpoint updated, `file_path` kept |
| `test_config_delete_accepts_remote_redis_entry` | M2 | PUT remote then DELETE → not refused (file_path guard holds) |

### Integration Tests
| Test | Description |
|---|---|
| `test_remote_definition_round_trips_through_yaml` (existing) | YAML writer keeps the remote fields (already on dev) |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py
- packages/ai-parrot-server/tests/handlers/test_post_registry_remote_kind.py
- packages/ai-parrot-server/tests/handlers/test_config_handler_remote_kind.py
- packages/ai-parrot/tests/registry/test_remote_kind.py
markers: none

### Test Data / Fixtures
```python
# Pattern already used by test_put_registry_remote_kind.py: call the handler method unbound with a
# SimpleNamespace "self" carrying _registry / _manager / logger / json_response / error.
# BotConfigHandler tests add: request (async json()), storage (async insert/get/save/delete),
# registry (a real AgentRegistry(agents_dir=tmp_path)) and _agent_name_from_request.
```

---

## 5. Acceptance Criteria

- [ ] AC1: `_post_registry` with a remote payload returns 200 with `kind`; the runtime metadata has the new
      endpoint and contract_categories; no warning about factory or instantiation is logged.
- [ ] AC2: `_post_registry` returns 500 (with `file_path`) when `register_remote` raises.
- [ ] AC3: remote entries created or updated through `_put_registry`/`_post_registry` record the YAML path
      as `file_path`.
- [ ] AC4: `BotConfigHandler.put` with a remote config returns 201, and the agent is in the runtime registry
      as a remote entry with `file_path == Path("redis")`.
- [ ] AC5: `BotConfigHandler.put` returns 500 when `register_remote` raises.
- [ ] AC6: `BotConfigHandler.patch` on a registered remote agent refreshes its runtime metadata, keeps its
      `file_path`, and returns 500 if re-registration raises.
- [ ] AC7: every Validation Contract file passes; `ruff check` is clean on the changed files.
- [ ] AC8: no public symbol, file or dependency beyond §3 Interface Skeletons and §6 Edit Sites; local-kind
      behaviour of all four paths is unchanged.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.registry import AgentKind, AgentRegistry, BotConfig, BotMetadata, RemoteAgentNotInstantiable  # verified: packages/ai-parrot/src/parrot/registry/__init__.py:2
from parrot.handlers.bots import ChatbotHandler  # verified: packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py:10
from parrot.handlers.config_handler import BotConfigHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/config_handler.py:31
# inside bots.py methods (pattern at bots.py:936):
from ..registry.registry import AgentKind
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/registry/registry.py
class AgentKind(str, Enum):                                   # line 55
    LOCAL = "local"; A2A = "a2a"; SQUAWK = "squawk"           # lines 58-60
class BotMetadata:                                            # line 68
    kind: AgentKind = AgentKind.LOCAL                         # line 88
    async def get_instance(self, *args, **kwargs) -> AbstractBot:  # line 110 — raises RemoteAgentNotInstantiable for kind != LOCAL (line 117)
class BotConfig(BaseModel):                                   # line 270
    kind: AgentKind = AgentKind.LOCAL                         # line 300
class AgentRegistry:
    def create_agent_factory(self, config: BotConfig) -> AgentFactory:  # line 944 — raises RemoteAgentNotInstantiable for kind != LOCAL (line 949)
    def register_remote(self, config: BotConfig) -> BotMetadata:        # line 1582 — stores factory=None, file_path=Path("remote"), mirrors Roost with replace=True; raises ValueError for LOCAL
    # load_agent_definition_file sets `remote.file_path = yaml_file` for remote entries (line 1136)

# packages/ai-parrot-server/src/parrot/handlers/bots.py
class ChatbotHandler(_PBACHandlerMixin, AbstractModel):       # line 386
    async def _put_registry(self, payload: dict):             # line 917; remote branch lines 936-961
    async def _post_registry(self, name: str, payload: dict): # line 1091; YAML overwrite ~1113, runtime update 1118, BotManager 1138

# packages/ai-parrot-server/src/parrot/handlers/config_handler.py
class BotConfigHandler(BaseView):                             # line 31
    registry -> AgentRegistry   (property: request.app["bot_manager"].registry)
    storage -> BotConfigStorage (property: request.app["bot_config_storage"])
    def _agent_name_from_request(self) -> Optional[str]
    async def put(self) -> web.Response:                      # line 256; runtime registration at 295
    async def delete(self) -> web.Response:                   # line 325; refuses when str(meta.file_path) != "redis"
    async def patch(self) -> web.Response:                    # line 366; runtime refresh at 435
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_post_registry` remote branch | `AgentRegistry.register_remote()` | method call | `registry.py:1582` |
| `put` / `patch` remote branch | `AgentRegistry.register_remote()` | method call | `registry.py:1582` |

### Does NOT Exist (Anti-Hallucination)
- ~~`AgentRegistry.register_config()`~~ / ~~`AgentRegistry.register_any()`~~: no kind-dispatching register
  helper exists (query: `grep -nE "def register" registry.py` → `register_remote`, `unregister`, and the
  local `register` only).
- ~~`ChatbotHandler._post_registry_remote()`~~: no separate remote update method. The branch lives inline.
- ~~`BotMetadata.update_from_config()`~~: no in-place refresh. Re-register instead.
- ~~config_handler tests~~: no `BotConfigHandler` test file exists under `packages/*/tests` (query:
  `grep -rlE "BotConfigHandler|config_handler" packages/ai-parrot-server/tests packages/ai-parrot/tests`
  → empty).

### Edit Sites (Blueprint Anchors)

Verified against: `ff22317fda`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/bots.py` | MODIFY | `                registry.register_remote(config)` | `bots.py:942` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/bots.py` | MODIFY | `        # Update runtime registry` | `bots.py:1118` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/config_handler.py` | MODIFY | `from ..registry import (` | `config_handler.py:23` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/config_handler.py` | MODIFY | `        # Register in runtime registry so it's immediately usable` | `config_handler.py:295` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/config_handler.py` | MODIFY | `            # Refresh the factory with updated config` | `config_handler.py:438` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_put_registry_remote_kind.py` | MODIFY | `async def test_put_registry_reports_failed_remote_registration(tmp_path) -> None:` | `test_put_registry_remote_kind.py:37` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_post_registry_remote_kind.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_config_handler_remote_kind.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Copy the `_put_registry` remote branch (bots.py:936–961): local import of `AgentKind`, `try`/`except
  Exception` around `register_remote`, `self.logger.warning(...)` plus `self.error(..., status=500)` on
  failure.
- Tests call the handler methods unbound with a `SimpleNamespace` "self", as
  `test_put_registry_remote_kind.py` does. `asyncio_mode = "auto"` is set in
  `packages/ai-parrot-server/pyproject.toml:153`; the existing file still marks `@pytest.mark.asyncio`, so
  keep that style.
- Run tests from the feature worktree with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`.

### Known Risks / Gotchas
- `register_remote` hard-codes `file_path=Path("remote")`. If a Redis-backed remote entry keeps that
  value, `BotConfigHandler.delete` (`str(meta.file_path) != "redis"`) refuses to delete it. Set
  `file_path` after the call, as `load_agent_definition_file` does.
- `register_remote` raises `ValueError` for a local config. The branch only calls it when
  `kind != AgentKind.LOCAL`.
- `BotConfigHandler.patch` merges only keys already in the dumped config. `kind`/`endpoint`/
  `contract_categories` are always dumped, so a PATCH can change them, and the merged config is
  re-validated by `BotConfig(**merged)` (`_kind_requirements`) before any registration.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:dffa480018627cc33b243daf370bff9c6e05ecca6c27ec10da11e5f05eddde27 evaluation_digest=sha256:f9dc14570e0e48aaed7ab719f8ee21bed112be9c070c687d700a1eb4c2a61315 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-d7f4c82be866.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, server, skills, tools
- Unmapped tags: handlers, ledger-fix, registry, remote-agents
- Targets resolved: 0/0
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
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "handlers",
      "ledger-fix",
      "registry",
      "remote-agents"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-d7f4c82be866.spec.md"
    }
  ],
  "evaluation_digest": "sha256:f9dc14570e0e48aaed7ab719f8ee21bed112be9c070c687d700a1eb4c2a61315",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:dffa480018627cc33b243daf370bff9c6e05ecca6c27ec10da11e5f05eddde27",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Should a failed remote registration be an error even though the persisted copy was written? —
      *Resolved*: yes. 500 with a message naming the persisted copy, matching `_put_registry`
      (bots.py:943–951) and the issue's "never a silent success".

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored from ledger issue
> `issue:62b48021d9ff` by `/sdd-fix`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none`. This is a bug fix inside existing handler methods. The method docstrings are updated
  in M1/M2, and no wiki page documents these handler internals.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Claude (`/sdd-fix`) | Initial spec from `issue:62b48021d9ff` |
