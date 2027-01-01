# TASK-7032: Saved MCP preference records carry the activating tenant and the config name

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

A saved MCP preference (`UserMCPServerConfig`) is keyed by user, agent and registry slug only. Two
later tasks need two more facts on the record:

- the **tenant that activated it**, so restore can refuse a preference activated under another
  tenant (`issue:fcdf25acdf61`, TASK-7034), and
- the **name of the live client** the factory produced, which for `websocket` and `quic` is a name
  the user chose and differs from the slug, so DELETE can find both (`issue:2260e96b14e7`, TASK-7035).

This task adds the two optional fields and makes both stores (DocumentDB and Redis) write and read
them. It changes no handler. The store key stays `(user_id, agent_id, server_name)`: the Redis
collection spec `USER_MCP_CONFIGS` is keyed that way and is not migrated. Implements spec §3
Module 3.

---

## Scope

**Ladder**: R6 · reuses `UserMCPServerConfig` (verified: `packages/ai-parrot/src/parrot/mcp/registry.py:96`) · est. 12 LOC

- Add `tenant: Optional[str] = None` and `config_name: Optional[str] = None` to `UserMCPServerConfig`.
- Write both fields in `MCPPersistenceService.save_user_mcp_config` (DocumentDB `$set`) and in
  `RedisMCPConfigStore.save`.
- Add one test per store.

**NOT in scope**: any handler (`mcp_helper.py`, `agent.py`); the store key or the
`USER_MCP_CONFIGS` collection spec; the Telegram store
(`parrot/integrations/telegram/mcp_persistence_redis.py`); migrating existing records (a record
without the fields loads with both `None`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | Two optional fields on `UserMCPServerConfig` |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py` | MODIFY | `$set` writes `tenant` and `config_name` |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py` | MODIFY | `save` writes `tenant` and `config_name` |
| `packages/ai-parrot/tests/unit/test_mcp_persistence.py` | MODIFY | One DocumentDB test |
| `packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py` | MODIFY | One Redis round-trip test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.mcp.registry import UserMCPServerConfig  # verified: packages/ai-parrot/src/parrot/mcp/registry.py:96
from parrot.handlers.mcp_persistence import MCPPersistenceService  # verified: packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py:53
from parrot.handlers import mcp_persistence  # verified: packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py:5
from parrot.userstore.testing import redis_test_settings  # verified: packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py:8
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/mcp/registry.py
class UserMCPServerConfig(BaseModel):  # line 96
    server_name: str = Field(..., description="Registry slug")  # line 115
    agent_id: str  # line 116
    user_id: str  # line 117
    params: Dict[str, Any] = Field(default_factory=dict, ...)  # line 118
    vault_credential_name: Optional[str] = Field(None, ...)  # line 122
    active: bool = True  # line 126
    created_at: Optional[str] = None  # line 127
    updated_at: Optional[str] = None  # line 128

# packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py
class MCPPersistenceService:  # line 53
    async def save_user_mcp_config(self, config: UserMCPServerConfig) -> None:  # line 66
        # update_data["$set"] (lines 97-102): params, vault_credential_name, active, updated_at
    async def load_user_mcp_configs(self, user_id: str, agent_id: str) -> List[UserMCPServerConfig]:  # line 121
        # builds UserMCPServerConfig(**doc) after doc.pop("_id", None) — new fields load without a change
    async def remove_user_mcp_config(self, user_id: str, agent_id: str, server_name: str) -> bool:  # line 166

# packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py
class RedisMCPConfigStore:  # line 15
    async def save(self, config: UserMCPServerConfig) -> None:  # line 21 — upsert(key, {...4 fields...}, on_insert={"created_at": now})
    async def load(self, user_id: str, agent_id: str) -> list[UserMCPServerConfig]:  # line 36 — UserMCPServerConfig(**doc)

# packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py
@pytest.fixture
async def svc(monkeypatch):  # line 12 — MCPPersistenceService on an isolated Redis test namespace
async def test_mcp_configs_redis_soft_delete(svc):  # line 21

# packages/ai-parrot/tests/unit/test_mcp_persistence.py
class TestMCPPersistenceService:  # line 52
    async def test_save_config_update_data_has_set(  # line 91 — shows how the tests read the `$set` document from the DocumentDb mock
```

### Does NOT Exist
- ~~`UserMCPServerConfig.tenant_id` / `.activator_tenant` / `.client_name`~~ — the new fields are named exactly `tenant` and `config_name`
- ~~a `tenant` component in `USER_MCP_CONFIGS`' key~~ — `CollectionSpec("user_mcp_configs", ("user_id", "agent_id", "server_name"), ("user_id", "agent_id"))` (`packages/ai-parrot/src/parrot/userstore/collections.py:20`) stays as it is
- ~~`MCPPersistenceService.load_user_mcp_config(...)` (singular)~~ — only `load_user_mcp_configs(user_id, agent_id)` exists

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_persistence.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/registry.py#UserMCPServerConfig",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py#MCPPersistenceService.save_user_mcp_config",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py#RedisMCPConfigStore.save"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Both fields are optional with default `None`, so every existing constructor call and every stored
  record keeps working.
- Both fields are written on every save (in `$set`, not `$setOnInsert`): a later activation under
  another tenant must replace the recorded tenant.
- Neither field is a secret; they are stored next to `params`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the two fields and their docstring lines to the model — *why*: both stores build the model from the stored document, so loading needs nothing else.
2. Add the two keys to both save paths — *why*: a field the store does not write is lost.
3. Add the two tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/mcp/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    active: bool = True' packages/ai-parrot/src/parrot/mcp/registry.py)
# BEFORE — insert above `    active: bool = True` (verified: registry.py:126)
    tenant: Optional[str] = Field(
        None,
        description="Tenant that activated the server (None: tenantless or recorded before FEAT-1106)",
    )
    config_name: Optional[str] = Field(
        None,
        description="Name of the live client the factory produced, when it differs from the slug",
    )
```
Also add to the class docstring's `Attributes:` list, after the `vault_credential_name` entry:
```
        tenant: Tenant that activated the server; ``None`` for a tenantless activation
            or a record written before FEAT-1106.
        config_name: Name the factory gave the live client (``websocket`` and ``quic``
            take a user-chosen name); ``None`` when unknown.
```

### `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"vault_credential_name": config.vault_credential_name,' packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py)
# AFTER — insert below `                "vault_credential_name": config.vault_credential_name,` (verified: mcp_persistence.py:99)
                "tenant": config.tenant,
                "config_name": config.config_name,
```

### `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"vault_credential_name": config.vault_credential_name,' packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py)
# AFTER — insert below `                "vault_credential_name": config.vault_credential_name,` (verified: mcp_persistence_redis.py:29)
                "tenant": config.tenant,
                "config_name": config.config_name,
```
**Why**: both stores keep one record per `(user_id, agent_id, server_name)`; the tenant is data on
that record, so a second activation overwrites it together with the credential name.

### `packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py` (MODIFY)
```python
# Append at the end of the file.
async def test_mcp_configs_redis_round_trips_tenant_and_config_name(svc):
    """The activating tenant and the live client name survive a save and a later save replaces them."""
    config = UserMCPServerConfig(
        server_name="websocket", agent_id="a1", user_id="35", tenant="acme", config_name="user-server"
    )
    await svc.save_user_mcp_config(config)
    loaded = (await svc.load_user_mcp_configs("35", "a1"))[0]
    assert (loaded.tenant, loaded.config_name) == ("acme", "user-server")
    await svc.save_user_mcp_config(config.model_copy(update={"tenant": None, "config_name": None}))
    replaced = (await svc.load_user_mcp_configs("35", "a1"))[0]
    assert (replaced.tenant, replaced.config_name) == (None, None)
```

### `packages/ai-parrot/tests/unit/test_mcp_persistence.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_save_config_update_data_has_set(' packages/ai-parrot/tests/unit/test_mcp_persistence.py)
# AFTER — insert below the body of `    async def test_save_config_update_data_has_set(` (verified: test_mcp_persistence.py:91),
# inside class TestMCPPersistenceService, with the same decorators and fixtures that test uses.
    async def test_save_config_writes_tenant_and_config_name(self, ...) -> None:
        """The `$set` document carries the activating tenant and the live client name."""
        # FILL IN: copy the arrange/act lines of test_save_config_update_data_has_set, saving
        #   UserMCPServerConfig(server_name="websocket", agent_id="a1", user_id="u1", tenant="acme",
        #   config_name="user-server"); then assert update_data["$set"]["tenant"] == "acme" and
        #   update_data["$set"]["config_name"] == "user-server" — bounded by AC5
```
**Why**: the DocumentDB path is mocked in this file; follow the neighbouring test for how the update
document is captured instead of inventing a new mock.

### FILL IN checklist
- [ ] `test_mcp_persistence.py::test_save_config_writes_tenant_and_config_name` — signature and arrange lines copied from the neighbouring test; bounded by AC5

---

## Acceptance Criteria

Covers: AC5

- [ ] `UserMCPServerConfig(server_name="x", agent_id="a", user_id="u")` still validates, with `tenant is None` and `config_name is None`
- [ ] Both stores write and read the two fields
- [ ] `ruff check` is clean on the five files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_mcp_persistence.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py -q`

---

## Test Specification

The two tests in the blueprint. The Redis test needs a reachable local Redis; the `svc` fixture
skips the test when there is none, and that skip is acceptable for this task (the DocumentDB test
always runs).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7032 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
