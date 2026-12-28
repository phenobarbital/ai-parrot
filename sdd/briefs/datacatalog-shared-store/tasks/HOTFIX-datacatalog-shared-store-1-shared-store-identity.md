# HOTFIX-datacatalog-shared-store-1: Share one PgCatalogStore per DSN and compare catalog stores by value identity

**Feature**: datacatalog-shared-store — from_config() catalogs cannot borrow catalog snapshots
**Spec**: `sdd/briefs/datacatalog-shared-store.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: owner request 2026-12-17

---

## Context

`DataCatalog.from_config` creates a new `PgCatalogStore` on every call, and `is_compatible_with` compares stores with `is`. As a result, two catalogs built from the same grant are never compatible. Scoped agents then never borrow the startup owner's snapshot cache, and they reload every public dataset. The brief's Root cause section has the details.

## Scope

1. In `packages/ai-parrot/src/parrot/datacatalog/pg.py`:
   - Add a module registry `_SHARED_STORES: dict[tuple[type, str], PgCatalogStore]`, guarded by a `threading.Lock`.
   - Add the read-only property `PgCatalogStore.identity`. It returns `("pg", self.dsn)`.
   - Add `@classmethod PgCatalogStore.shared(cls, dsn: str | None = None) -> PgCatalogStore`. It resolves `dsn or default_dsn` and returns the store registered for `(cls, resolved_dsn)`, creating it on first use.
   - Add the module function `reset_shared_catalog_stores() -> None`, which empties the registry. It is for tests and does no I/O.
   - Keep the DSN out of `repr`, out of `str` and out of every log line.
2. In `packages/ai-parrot/src/parrot/datacatalog/catalog.py`:
   - Add `_same_store(a: object, b: object) -> bool`:
     - True when `a is b`.
     - Otherwise True only when `type(a) is type(b)`, `getattr(a, "identity", None)` is not None, and it equals `getattr(b, "identity", None)`.
   - In `DataCatalog.is_compatible_with`, replace `owner.store is self.store` with `_same_store(owner.store, self.store)`. Update the docstring: the same store now means the same object, or the same type and value identity.
   - Change `DataCatalog.from_config` to `return cls(PgCatalogStore.shared(), grant=grant)`.
3. Add the tests in the Test Specification.

**NOT in scope**:

- Connection pooling and `get_many` (HOTFIX-datacatalog-shared-store-2).
- The behaviour of `PgCatalogStore.__init__`.
- `InMemoryCatalogStore` and the `CatalogStore` protocol.
- `DataCatalogHandler.store`.
- The other `from_config` call sites, which benefit through `from_config`.
- `DATA_CATALOG_TTL`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/pg.py` | MODIFY | registry, `identity`, `shared()`, `reset_shared_catalog_stores()` |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | `_same_store`, `is_compatible_with`, `from_config` |
| `packages/ai-parrot/tests/datacatalog/test_shared_store.py` | CREATE | offline unit tests |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | borrow between `from_config` catalogs |

---

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev b26bf3d48d, 2026-12-17)

- `packages/ai-parrot/src/parrot/datacatalog/pg.py:13` — `from parrot.conf import default_dsn`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:187` — `class PgCatalogStore:`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:195` — `def __init__(self, dsn: str | None = None) -> None:`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:201` — `self.dsn = dsn or default_dsn`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:205` — `def _get_db(self) -> AsyncDB:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:31` — `from .pg import PgCatalogStore`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:264` — `class DataCatalog:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:294` — `def is_compatible_with(self, owner: DataCatalog) -> bool:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:303` — `and owner.store is self.store`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:308` — `def share_metadata_from(self, owner: DataCatalog) -> bool:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:329` — `def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:334` — `return cls(PgCatalogStore(), grant=grant)`
- `packages/ai-parrot/src/parrot/datacatalog/store.py:17` — `class CatalogStore(Protocol):` (`get`, `list`, `save`, `delete` only)
- `packages/ai-parrot/src/parrot/datacatalog/store.py:55` — `class InMemoryCatalogStore:`
- `packages/ai-parrot/src/parrot/bots/data.py:755` — `def borrow_catalog_snapshots(self, owner: PandasAgent) -> bool:`
- `packages/ai-parrot/src/parrot/bots/data.py:777` — `if mine is None or theirs is None or not mine.is_compatible_with(theirs):`
- `packages/ai-parrot/src/parrot/bots/data.py:806` — `async def _start_catalog_snapshots(self) -> None:`
- `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py:191` — the `rows` fixture (offline fetches, STATIC_DIR under tmp)
- `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py:205` — `def _snapshot_agent(`; line 219 sets `agent._dataset_manager.data_catalog = DataCatalog(store, grant=grant)`
- `packages/ai-parrot/tests/datacatalog/test_store.py:452` — fresh-connection test that must keep passing unchanged

### Does NOT Exist

- ~~`PgCatalogStore.shared`~~, ~~`PgCatalogStore.identity`~~, ~~`_SHARED_STORES`~~, ~~`reset_shared_catalog_stores`~~, ~~`_same_store`~~: this task adds them.
- ~~`CatalogStore.identity`~~: do not add it to the protocol; read it with `getattr`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/datacatalog/pg.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/datacatalog/catalog.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/datacatalog/test_shared_store.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.is_compatible_with",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.from_config"
  ]
}
```

---

## Implementation Notes

- Keep the `type(a) is type(b)` check. Value identity must not let a subclass that filters or rewrites rows borrow a plain store's snapshots, or the other way round.
- Include `cls` in the registry key, so that a subclass calling `shared()` gets its own instance.
- Use a `threading.Lock` for the registry: `from_config` is called from synchronous code.
- Do not change how `PgCatalogStore()` is built by default. `test_store.py:452` and `DataCatalogHandler.store` rely on it.
- Keep the diff minimal and do not reformat unrelated lines.

---

## Acceptance Criteria

- [ ] **AC-1**: The shared registry returns one store per class and DSN:
      - `PgCatalogStore.shared() is PgCatalogStore.shared()`;
      - `PgCatalogStore.shared("postgres://a") is not PgCatalogStore.shared("postgres://b")`;
      - `PgCatalogStore() is not PgCatalogStore.shared()`.
- [ ] **AC-2**: Two `DataCatalog.from_config(g)` calls for the same `g` hold the same store object. `is_compatible_with` is True, and so is `share_metadata_from`.
- [ ] **AC-3**: Two catalogs over distinct `PgCatalogStore("postgres://a")` objects are compatible. They are incompatible with `"postgres://b"`, and still incompatible with a different grant or TTL.
- [ ] **AC-4**: A subclass of `PgCatalogStore` on the same DSN is incompatible with a plain `PgCatalogStore`.
- [ ] **AC-5**: Two `InMemoryCatalogStore` instances are incompatible, and the same instance is compatible (unchanged).
- [ ] **AC-6**: For a store built with a DSN that contains a password, neither `repr(store)` nor `str(store)` contains that password.
- [ ] **AC-7**: `PandasAgent.borrow_catalog_snapshots` returns True for an owner and a borrower when:
      - both managers use `DataCatalog.from_config(<same grant>)`;
      - both use the same enabled policy with `preload=False`.
      The borrower then holds the owner's cache. The test needs no database.
- [ ] **AC-8**: The validation commands pass. `test_store.py` and `test_catalog.py` are unchanged, and `ruff check` is clean on the changed files.

---

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_shared_store.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_catalog.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_store.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/datacatalog/test_shared_store.py — offline; PgCatalogStore() never connects on construction
import pytest

from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.pg import PgCatalogStore, reset_shared_catalog_stores
from parrot.datacatalog.store import InMemoryCatalogStore

GRANT = {"products": ["verizon"]}


@pytest.fixture(autouse=True)
def _clean_registry():
    reset_shared_catalog_stores()
    yield
    reset_shared_catalog_stores()


def test_shared_store_is_one_per_class_and_dsn(): ...          # AC-1
def test_from_config_catalogs_are_compatible(): ...            # AC-2
def test_value_identity_on_the_same_dsn(): ...                 # AC-3 (other DSN, grant, ttl stay incompatible)
def test_subclass_is_not_compatible_with_plain_store(): ...    # AC-4
def test_in_memory_stores_keep_object_identity(): ...          # AC-5
def test_dsn_secret_not_in_repr(): ...                         # AC-6
```

```python
# packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py — add next to the snapshot tests
@pytest.mark.asyncio
async def test_from_config_catalogs_borrow(rows: _Rows) -> None:  # AC-7
    policy = DatasetCachePolicy(enabled=True, scope="application", preload=False)
    owner = _snapshot_agent("owner", InMemoryCatalogStore(), policy)
    borrower = _snapshot_agent("borrower", InMemoryCatalogStore(), policy)
    owner._dataset_manager.data_catalog = DataCatalog.from_config({"products": ["verizon"]})
    borrower._dataset_manager.data_catalog = DataCatalog.from_config({"products": ["verizon"]})
    await owner._start_catalog_snapshots()          # preload=False: no fetch, no database
    assert borrower.borrow_catalog_snapshots(owner)
    assert borrower.__dict__["_catalog_snapshot_cache"] is owner.__dict__["_catalog_snapshot_cache"]
```

---

## Agent Instructions

1. Work in this brief's worktree, never on `dev`.
2. Read the brief and verify every anchor above before you edit anything.
3. Implement, run the validation commands, and commit only the files listed above.
4. Close the task with `parrot sdd task close HOTFIX-datacatalog-shared-store-1 datacatalog-shared-store verified`.

---

## Completion Note

Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 212s

Implemented `PgCatalogStore.shared()` (per class+DSN registry, locked), `identity` property, `reset_shared_catalog_stores()`, `_same_store()` value-identity gate in `DataCatalog.is_compatible_with`, and `from_config` now uses `shared()`. Review: zero corrections. Validation: datacatalog tests (51) and test_scoped_bot_lifecycle (44) pass, ruff clean. The broad merge-tier sweep timed out at 900 s on unrelated PandasAgent tests; it is re-run once for both tasks at the end.

