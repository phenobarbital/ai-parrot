---
jira: NAV-11100
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [crews, multi-tenant, redis, security]
docs:
  policy: required
  pages:
    - wiki/bots/orchestration/crew-definition-storage.md
    - wiki/bots/crew_handler.md
---

# Feature Specification: Crew Redis Persistence Fixes (legacy key tenant ownership)

**Feature ID**: FEAT-1100
**Date**: 2026-12-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.5

---

## 1. Motivation & Business Requirements

### Problem Statement

`issue:1e6123f22ebd` (vulnerability, major). For the default tenant `global`, `CrewRedis` falls back to the
pre-tenant key `crew:{name}`. That key shares its namespace with the tenant keys `crew:{tenant}:{name}`, so the
name `acme:sales` builds `crew:acme:sales`, which is tenant acme's own crew `sales`. A default-tenant caller who
sends that name can therefore:

- read acme's crew (`load_crew`, `load_crew_by_id`, `snapshot_crew`) or learn that it exists (`crew_exists`);
- delete it (`delete_crew`, `delete_snapshot`). The same construction reaches acme's indexes: the name `acme:list`
  builds `crew:acme:list`.

FEAT-1099 blocks the read in the scheduler's `CrewResolver` only.

### Goals

- G1. A legacy-key fallback only ever reads, reports or deletes a definition that belongs to the default tenant and
  was stored under the requested name.
- G2. A new crew cannot take a name that makes such a key.
- G3. Existing default-tenant crews, including those whose name contains `:`, keep loading, updating and deleting.

### Non-Goals (explicitly out of scope)

- Changing the Redis key format or migrating stored keys.
- Deferred: the reverse direction, a tenant key read that finds a default-tenant legacy crew whose name is
  `{tenant}:{name}` — needs a decision on namespaced payloads stored without a tenant; tracked in the ledger.
- Deferred: reserved names such as `list` that collide with keys of the crew's own tenant — tracked in the ledger.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:529cb2d2747a3a9dfe84cb756e17546e36d2c1df331c78ea755a91bb504d2bc5 evaluation_digest=sha256:c3f5d1bef643fc16bcd5cf723b8d2230c98515d97f964de02444a266609573f7 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`CrewRedis` gets one private helper that decodes the owner `(name, tenant)` recorded in a legacy payload. A legacy
value is used only when that owner is `(requested name, "global")`; a payload without a tenant counts as `global`,
as the model does. Checking the name as well as the tenant also stops `global:foo` from acting as an alias of `foo`.

- `load_crew`, `crew_exists`: a legacy value with another owner is treated as absent. `load_crew_by_id` inherits
  this through `load_crew`.
- `delete_crew`: reads and checks the legacy value before it deletes anything, and fails closed: a value that is
  foreign, unreadable or not a string is left in place. The delete is a compare-and-delete, because a tenant can save
  its own crew over that key at any time. The legacy id mapping is removed only while it still holds the crew's name.
- `snapshot_crew`: with a namespaced definition present, a foreign legacy value (or a key that is not a string) is ignored and flagged in the
  snapshot, so that `delete_snapshot` leaves it alone. With no namespaced definition it raises `ValueError`, which
  the listing already logs and skips and the migration reports as failed. Unreadable values keep today's behaviour.

The crew API (`PUT /api/v1/crew`) answers 400 to a new name that contains `:`. The check runs in the handler, before
the Redis-mode update removes the stored crew; an update that keeps the existing name is accepted.

### Component Diagram
```
CrewHandler.put ──(name rule)──→ BotManager ──→ CrewDefinitionStorage ──→ CrewRedis ──(owner check)──→ legacy key
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `CrewDefinitionStorage` | unchanged caller | relies on `ValueError` from `snapshot_crew` being skipped |
| `BotManager` | unchanged caller | `get_crew` / `remove_crew` benefit without changes |

### Data Models

`CrewRedisSnapshot` gains `legacy_foreign: bool = False`.

### New Public Interfaces

None.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Legacy key ownership | R7 | `CrewRedis._normalize_tenant` — verified: `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py:121`. Nothing decodes a payload's owner: Does NOT Exist `CrewRedis._legacy_owner` (query: `grep -rn "_owner\|owned" packages/ai-parrot-server/src/parrot/handlers/crew`) | G1, G3, AC1, AC2, AC3, AC4, AC5, AC6 | 3 private helpers, 1 field, 5 call sites | ~75 |
| M2: Crew name rule | R7 | `CrewHandler.put` — verified: `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py:273`. No name validation exists: Does NOT Exist `CrewDefinition` name validator (query: `grep -n "field_validator" packages/ai-parrot/src/parrot/models/crew_definition.py`) | G2, G3, AC7, AC8 | 1 private function, 3 call sites | ~20 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 2 · deferred 2 · est. new LOC 95

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | | touches a trust boundary |
| M2 | no | | touches a trust boundary |

### Module 1: Legacy key ownership
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py`
- **Responsibility**: use a legacy value only when it is the default tenant's own
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies redis_persistence.py:19 (CrewRedisSnapshot)
  legacy_foreign: bool = False  # the legacy key holds another crew's definition and must not be touched

  # modifies redis_persistence.py:145 (CrewRedis)
  def _legacy_owner(self, raw: str) -> tuple[str, str] | None:
      """Return the (name, tenant) recorded in a stored payload, or None when it cannot be read."""
  async def _get_owned_legacy(self, name: str) -> str | None:
      """Return the legacy payload of ``name`` only when it is the default tenant's own; Redis outages propagate."""
  async def _delete_if_unchanged(self, key: str, expected: str) -> int:
      """Atomically delete a legacy key that still holds ``expected``; a tenant may take the key over at any time."""
  ```

### Module 2: Crew name rule
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py`
- **Responsibility**: refuse `:` in the name of a new or renamed crew
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies handler.py:28 (module level)
  def _crew_name_error(name: str, current_name: str | None = None) -> str | None:
      """Return the 400 message for a new name containing ':', or None when the name is accepted or unchanged."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_default_tenant_cannot_load_foreign_crew` | M1 | by name, by id mapping, `crew_exists`, metadata |
| `test_default_tenant_cannot_delete_foreign_crew` | M1 | acme's crew, id mapping and list survive |
| `test_delete_leaves_foreign_index_keys` | M1 | names `acme:list` and `acme:id:id-1` |
| `test_own_legacy_crew_still_works` | M1 | plain and `:` names, payload without a tenant |
| `test_snapshot_rejects_foreign_only_source` | M1 | `ValueError` |
| `test_snapshot_cleanup_keeps_foreign_legacy_key` | M1 | own namespaced crew is cleaned, acme's remains |
| `test_create_rejects_colon_in_name` | M2 | 400, nothing registered |
| `test_update_colon_name_rules` | M2 | same name accepted; rename refused before removal |

### Integration Tests
| Test | Description |
|---|---|
| `test_crew_definition_storage.py`, `test_crew_storage_wiring.py` | existing storage and manager flows stay green |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py
- packages/ai-parrot-server/tests/unit/test_crew_redis_legacy_payloads.py
- packages/ai-parrot-server/tests/unit/test_crew_definition_storage.py
- packages/ai-parrot-server/tests/unit/test_crew_definition_docs.py
- packages/ai-parrot-server/tests/manager/test_crew_storage_wiring.py
- packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py
markers: none

### Test Data / Fixtures

The `FakeRedis` double in `test_crew_redis_snapshot.py`, extended with the commands `delete_crew` uses.

---

## 5. Acceptance Criteria

- [ ] **AC1** Loading `acme:sales` for the default tenant, by name or through an id mapping, does not return tenant acme's crew `sales`.
- [ ] **AC2** `crew_exists` reports `acme:sales` as absent for the default tenant when only acme's crew exists.
- [ ] **AC3** Deleting `acme:sales` for the default tenant leaves acme's definition, id mapping and crew list unchanged.
- [ ] **AC4** Deleting a name that builds another tenant's index key leaves that key unchanged.
- [ ] **AC5** Snapshot and conditional cleanup neither return nor delete a legacy value that belongs to another tenant.
- [ ] **AC6** A default-tenant crew stored under a legacy key still loads and deletes, including one with `:` in its name or no stored tenant.
- [ ] **AC7** Creating a crew, or renaming one, to a name containing `:` returns 400 and changes nothing.
- [ ] **AC8** Updating an existing crew that already has `:` in its name is accepted when the name does not change.
- [ ] **AC9** The two wiki pages in §10 describe the new behaviour.
- [ ] **AC10** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.handlers.crew.redis_persistence import CrewRedis, CrewRedisCleanupResult  # verified: packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py:10
from redis.exceptions import ResponseError  # redis-py; raised by GET on a non-string key
```

### Existing Class Signatures
```python
# packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py
class CrewRedisSnapshot(BaseModel)  # line 19
def _normalize_tenant(tenant: Optional[str]) -> str  # line 121 — ``tenant or "global"``
def _get_legacy_key(self, name: str) -> str  # line 145
async def snapshot_crew(self, name: str, tenant: Optional[str] = None) -> Optional[CrewRedisSnapshot]  # line 213
async def delete_snapshot(self, snapshot: CrewRedisSnapshot) -> CrewRedisCleanupResult  # line 247
async def load_crew(self, name: str, tenant: Optional[str] = None) -> Optional[CrewDefinition]  # line 371
async def delete_crew(self, name: str, tenant: Optional[str] = None) -> bool  # line 437
async def crew_exists(self, name: str, tenant: Optional[str] = None) -> bool  # line 530
# packages/ai-parrot-server/src/parrot/handlers/crew/handler.py
class CrewHandler(BaseView): async def put(self)  # line 273
# packages/ai-parrot/src/parrot/models/crew_definition.py
class CrewDefinition(BaseModel): tenant: str = "global"  # line 185
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `CrewRedis._get_owned_legacy` | `load_crew`, `delete_crew`, `crew_exists` | method call | `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py:388` |
| `_crew_name_error` | `CrewHandler.put`, `CrewHandler.upload` | function call | `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py:325` |

### Does NOT Exist (Anti-Hallucination)
- ~~`CrewRedis._legacy_owner`~~ — nothing decodes the owner of a stored payload today
- ~~`CrewDefinition` name validator~~ — the model accepts any name, and must: stored crews with `:` have to load
- ~~`fakeredis`~~ — not installed; use the `FakeRedis` double

### Edit Sites (Blueprint Anchors)

Verified against: 460e96ac26

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | `mapping_ids: list[str] = Field(default_factory=list)` | `redis_persistence.py:27` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | `def _get_legacy_list_key(self) -> str:` | `redis_persistence.py:148` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | `legacy_raw = await self.redis.get(self._get_legacy_key(name))` | `redis_persistence.py:230` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | `legacy_key = self._get_legacy_key(snapshot.name) if is_global else namespaced_key` | `redis_persistence.py:271` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | `data = await self.redis.get(legacy_key)` | `redis_persistence.py:388` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | `legacy_result = await self.redis.delete(legacy_key)` | `redis_persistence.py:461` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | `exists = await self.redis.exists(legacy_key)` | `redis_persistence.py:547` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/README_REDIS_PERSISTENCE.md` | MODIFY | `An absent tenant normalizes to` | `README_REDIS_PERSISTENCE.md:166` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py` | MODIFY | `# if crew_id is provided, then is an update` | `handler.py:325` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py` | MODIFY | `_, existing_def = existing_crew` | `handler.py:334` | 1 |
| `packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py` | MODIFY | `async def smembers(self, key: str) -> set[str]:` | `test_crew_redis_snapshot.py:26` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py` | MODIFY | `assert manager.persist_crew_update.await_count == 2` | `test_crew_storage_errors.py:208` | 1 |
| `wiki/bots/orchestration/crew-definition-storage.md` | MODIFY | `- Migration retains unreadable, conflicting, concurrently changed, or cleanup-failed Redis sources for operator` | `crew-definition-storage.md:94` | 1 |
| `wiki/bots/crew_handler.md` | MODIFY | `Invalid request format or missing required fields` | `crew_handler.md:96` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Compare the owner recorded in the payload, never a prefix parsed out of the name.
- Read and check before the first delete; a Redis outage must not leave a half-deleted crew.

### Known Risks / Gotchas
- `GET` on a list or set key raises `redis.exceptions.ResponseError`; treat it as "not the default tenant's crew".
- Do not put the name rule in `add_crew` or `save_crew`: a Redis-mode update removes the crew and adds it again, so a
  refusal there would lose it.
- `delete_snapshot` must still remove the name from the legacy list when the legacy key is foreign, or the entry
  stays in the inventory with no source.
- The `handler` in the tests is a `MagicMock`, so the name rule is a module function, not a method.
- A legacy payload whose JSON cannot be read is no longer removed by `delete_crew`; it stays for the operator.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:529cb2d2747a3a9dfe84cb756e17546e36d2c1df331c78ea755a91bb504d2bc5 evaluation_digest=sha256:c3f5d1bef643fc16bcd5cf723b8d2230c98515d97f964de02444a266609573f7 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/crew-redis-persistence-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: crews, multi-tenant, redis, security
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
      "server"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "crews",
      "multi-tenant",
      "redis",
      "security"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/crew-redis-persistence-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:c3f5d1bef643fc16bcd5cf723b8d2230c98515d97f964de02444a266609573f7",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:529cb2d2747a3a9dfe84cb756e17546e36d2c1df331c78ea755a91bb504d2bc5",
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
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] Should the reverse direction (a tenant reading a default-tenant legacy crew named `{tenant}:{name}`) be closed too? — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the spec comes from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/bots/orchestration/crew-definition-storage.md` — update: legacy keys are used only for the default tenant's own crews
  - `wiki/bots/crew_handler.md` — update: `:` is refused in new crew names
- **API modules**: none

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | Jesus Lara | Initial draft from `issue:1e6123f22ebd` |
| 0.2 | 2026-12-30 | Jesus Lara | After code review: atomic legacy delete, guarded id mapping, index keys in snapshots |
