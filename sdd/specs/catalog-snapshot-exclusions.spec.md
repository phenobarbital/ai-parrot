---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [datasets, data-catalog, snapshots, sessions]
docs:
  policy: required
  pages: [wiki/tools/data-catalog.md]
  api_modules: [parrot.tools.dataset_manager.catalog_snapshots, parrot.tools.dataset_manager.tool]
---

# Feature Specification: Catalog Snapshot Exclusions

**Feature ID**: FEAT-1072
**Date**: 2026-12-21
**Author**: Jesus Lara / Claude
**Status**: approved
**Target version**: next feature release (after 3.1.0)

---

## 1. Motivation & Business Requirements

### Problem Statement

With a `DatasetCachePolicy(enabled=True)` (FEAT-1034), the worker's `CatalogSnapshotCache` publishes **every**
public, tenant-agnostic `query_slug` entry of the owner's grant: the startup instance loads each one at
configuration (`preload=True`) and reloads it every `refresh_interval`. An agent cannot keep one granted entry out
of that cache and let sessions load it only when a question needs it. The only ways out today are side effects:
make the entry non-public (which needs a catalog clearance policy for every caller), or set `tenant_key` /
`connection_env` on an entry that has no use for them.

The case that raised it: the host agent `verizon_analyst` (navigator-agent-server) added two QuerySource slugs,
`verizon_metrics_trend_html` (488 rows, ~9 s) and `verizon_visits_distance_mileage_html` (5,143 rows, ~10 s), next to
its two high-traffic slugs. The owner wanted the new two loaded on demand. Under FEAT-1034 they are preloaded and
refreshed hourly on every worker, whether any session uses them or not. For these two the cost is small, and the
agent keeps them preloaded for now. Larger or rarely used slugs would pay a load and an hourly refresh per worker for
data nobody asked for, and would lengthen the bounded cold load (`load_timeout_seconds`) that every first turn waits
on.

### Goals
- G1. An agent or host can name catalog entries that the shared snapshot cache never loads, publishes, refreshes or
  adopts, in the same trusted `DatasetCachePolicy` that already carries `source_revisions`.
- G2. Excluded entries keep working in every session through the existing per-session lazy path (registered
  unloaded, fetched by `fetch_dataset` when used), and they do not count as cache misses.
- G3. Without exclusions, behaviour is exactly that of FEAT-1034.

### Non-Goals (explicitly out of scope)
- No change to the lazy fetch path, to catalog resolution, PBAC, grants or tenant filters.
- No per-session or per-user caching of excluded entries: each session that uses one fetches it itself, as today
  for entries the cache does not hold.
- No change to how `borrow_catalog_snapshots` decides compatibility: it already compares the whole policy.
- Deferred: a per-entry snapshot flag in the catalog row (`payload.metadata`) — worth building only if catalog
  administrators, not agent or host code, must decide what is shared. See §Decisions.
- Deferred: an allowlist form (`include_entries`) — worth building when an agent wants a few shared entries out of
  many granted ones.
- Deferred: excluding by `entry_id` — ids differ per environment, names do not; revisit if two grants of one worker
  expose the same name for different entries.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:64661cef5605b807bd02f165d7282958c34471b9ed7730e9087adc9945df145f evaluation_digest=sha256:85e35539f229a1dde44ed132c6211f5beabfb7327b14959220e4110b90706fb9 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`DatasetCachePolicy` gains one trusted field, `exclude_entries: frozenset[str]` (catalog entry names, default
empty). Two existing fail-closed checks honour it:

1. **Publisher** — `CatalogSnapshotCache._eligible_descriptors` skips an entry whose `entry.name` is excluded, so the
   owner never fetches, publishes or refreshes it. The existing `refresh` loop then drops any record that is no
   longer eligible.
2. **Adopter** — `DatasetManager._snapshot_binding_fingerprint` returns `None` when the verified stored row's
   `name` is excluded in the manager's own policy. `seed_public_snapshot` already treats `None` as "never adopt",
   without counting a hit or a miss, so the session keeps the entry lazy.

Nothing else changes. Sessions already register every trusted catalog slug lazily when a policy is enabled
(`_replay_datasources` → `_register_lazy_catalog_slug`), and an unloaded entry is fetched by `fetch_dataset` on first
use. The policy is a frozen model compared with `==` in `borrow_catalog_snapshots`, so an owner and a borrower that
declare different exclusions never share a cache: the borrower keeps loading privately, which is the existing
safe fallback.

Matching is by **catalog entry name** (`CatalogEntry.name`), the name an agent writes in its catalog definition.
It is validated with the catalog's own `CATALOG_NAME_PATTERN`, so a typo in case or a dotted, tenant-prefixed
exposed name fails at construction instead of silently excluding nothing. An excluded entry's
`source_revisions` value, if any, is ignored.

### Component Diagram
```
DatasetCachePolicy(exclude_entries={"b"})
      │
      ├─▶ CatalogSnapshotCache._eligible_descriptors ──▶ publishes "a" only (preload + run_due)
      │
      └─▶ DatasetManager._snapshot_binding_fingerprint ──▶ None for "b" ──▶ seed_public_snapshot keeps "b" lazy
                                                                      │
                                     fetch_dataset("b") on first use ◀┘  (existing lazy path, per session)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DatasetCachePolicy` | extends | one field + validator; frozen, `extra="forbid"` unchanged |
| `CatalogSnapshotCache._eligible_descriptors` | modifies | one `continue` before the entry id is computed |
| `DatasetManager._snapshot_binding_fingerprint` | modifies | one early `return None` after the policy is read |
| `DatasetManager._register_lazy_catalog_slug` / `fetch_dataset` | uses (unchanged) | the on-demand path for excluded entries |
| `PandasAgent.borrow_catalog_snapshots` | uses (unchanged) | `policy != owner._effective_cache_policy()` covers the new field |

### Data Models
```python
class DatasetCachePolicy(BaseModel):  # existing, frozen
    ...
    source_revisions: dict[str, str]
    exclude_entries: frozenset[str]   # new; default frozenset()
```

### New Public Interfaces
```python
DatasetCachePolicy(enabled=True, exclude_entries={"verizon_metrics_trend_html"})
```
No new class, function or module.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: policy field and publisher skip | R6 | `CATALOG_NAME_PATTERN` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:16`; validator pattern of `_validate_source_revisions` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:48` | G1, G3, AC1, AC2 | one policy field with its validator; one `continue` in `_eligible_descriptors` | ~14 |
| M2: adopter skip | R6 | fail-closed `return None` of `_snapshot_binding_fingerprint` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3785`; lazy registration `_register_lazy_catalog_slug` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3983`; `fetch_dataset` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5459` | G2, G3, AC3, AC4 | one early `return None` | ~3 |
| M3: wiki | R6 | policy table of `wiki/tools/data-catalog.md:112` | AC6 | one table row, one paragraph | ~0 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 0 · deferred 3 · est. new LOC ~17

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: policy field and publisher skip | yes | field name, type, default, validator message and skip site fixed in the skeleton below | — |
| M2: adopter skip | yes | check `stored.name` (the verified stored row), placed right after `if policy is None: return None` | — |
| M3: wiki | yes | table row after `source_revisions`; paragraph after "Anonymous grant semantics" | — |

### Module 1: Policy field and publisher skip
- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py`
- **Responsibility**: Add `exclude_entries` to `DatasetCachePolicy`, validated with `CATALOG_NAME_PATTERN`, and skip
  excluded entries in `CatalogSnapshotCache._eligible_descriptors`.
- **Depends on**: nothing.
- **Tests**: `packages/ai-parrot/tests/datacatalog/test_catalog.py` (rows M1 in §4).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py  (modifies :24, :30-55, :191-203)
  from parrot.tools.dataset_manager.config import CATALOG_NAME_PATTERN  # verified: packages/ai-parrot/src/parrot/datacatalog/models.py:53 imports it the same way

  class DatasetCachePolicy(BaseModel):  # verified: catalog_snapshots.py:30
      ...
      source_revisions: dict[str, str] = Field(default_factory=dict)  # verified: catalog_snapshots.py:44
      exclude_entries: frozenset[str] = Field(default_factory=frozenset)
      """Catalog entry names the shared cache never loads, publishes, refreshes or adopts.

      Sessions still see these entries through their own catalog view and fetch them on demand.
      Part of policy equality, so borrowers must declare the same set (FEAT-1034 borrow rule).
      """

      @field_validator("exclude_entries")
      @classmethod
      def _validate_exclude_entries(cls, value: frozenset[str]) -> frozenset[str]:
          """Accept only catalog entry names (`CATALOG_NAME_PATTERN`).

          Raises:
              ValueError: naming the first value that is not a string matching the pattern
                  (blank, upper case, dotted tenant-prefixed names).
          """

  class CatalogSnapshotCache:
      def _eligible_descriptors(self, view: Any, grant: Any) -> dict[str, tuple[dict[str, Any], str, str | None]]:  # verified: catalog_snapshots.py:191
          """Keep allowlisted public query_slug descriptors with a representable identity.

          Entries whose `entry.name` is in `policy.exclude_entries` are skipped: never fetched, published or
          refreshed; a record published before is dropped by `refresh` like any withdrawn entry.
          """
  ```

### Module 2: Adopter skip
- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
- **Responsibility**: `_snapshot_binding_fingerprint` returns `None` for an excluded entry, so
  `seed_public_snapshot` neither adopts nor counts it and the session keeps it lazy.
- **Depends on**: M1 (reads `DatasetCachePolicy.exclude_entries`).
- **Tests**: `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`,
  `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (rows M2 in §4).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py  (modifies :3784-3787)
  class DatasetManager:
      def _snapshot_binding_fingerprint(
          self, name: str, entry: DatasetEntry, cache: CatalogSnapshotCache, stored_rows: Mapping[str, Any]
      ) -> Optional[str]:  # verified: tool.py:3749
          """Recompute the canonical §2 fingerprint of the server-created binding under `name`.

          Returns None (fail closed) for governed, masked, private, user-added, refresh-bound or unregistered
          entries, for any identity the cache did not publish, and for an entry whose verified stored row
          `name` is in this manager's `policy.exclude_entries` (it stays lazy; not a hit, not a miss).
          """
  ```

### Module 3: Wiki
- **Path**: `wiki/tools/data-catalog.md`
- **Responsibility**: Add an `exclude_entries` row to the policy table and a short paragraph: excluded entries stay
  on the per-session lazy path, are matched by catalog entry name, ignore `source_revisions`, and must be equal on
  owner and borrowers.
- **Depends on**: M1 (documents its field).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_policy_exclude_entries_validation` | M1 | default `frozenset()`; a list input becomes a frozenset; `""`, `"Visits"` and `"tenant.visits"` raise `ValidationError`; two policies differing only in `exclude_entries` are unequal |
| `test_excluded_entries_are_never_published` | M1 | two public entries, `exclude_entries={"visits"}`: `refresh` + `run_due` fetch `sales` once and `visits` never; one snapshot key; a later due pass still never fetches `visits` |
| `test_excluded_entry_is_never_adopted` | M2 | a lazy session manager whose policy excludes `sales`: `seed_public_snapshot` returns `()`, the entry's `_df` stays `None`, and `_record_catalog_adoption` is not called with a miss for it |

M1 and M2 are single changes (R6), but each adds a branch: the validator and the publisher skip (M1), the adopter skip (M2).
The rows above test only those new branches, not the reused code around them (ladder L9 warning, justified).

### Integration Tests
| Test | Description |
|---|---|
| `TestCatalogSessionSnapshotAdoption::test_catalog_session_excluded_slug_loads_on_demand` | policy excludes `visits`: publication fetches only `public_sales`; `configure_dataset_manager` registers both lazily; `seed_public_snapshot` returns `("sales",)` with no fetch; `fetch_dataset("visits")` then runs exactly one fetch of `public_visits` |

### Validation Contract

tests:
- packages/ai-parrot/tests/datacatalog/test_catalog.py
- packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
- packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
markers: none

### Test Data / Fixtures
Reuse the existing offline helpers: `_public_slug_entry`, `_saved_store`, `_snapshot_manager` and
`_patch_snapshot_staging` (`test_catalog.py`); `_published_cache` and `_lazy_session_manager`
(`test_dataset_manager_catalog.py`); `_public_slug_store`, `_count_slug_fetches`, `_published_public_cache` and
`_catalog_agent` (`test_dataset_refresh_sessions.py`). No new fixtures.

---

## 5. Acceptance Criteria

- [ ] AC1: `DatasetCachePolicy().exclude_entries == frozenset()`; `DatasetCachePolicy(exclude_entries=["visits"])`
      stores `frozenset({"visits"})`; a blank, upper-case or dotted name raises `pydantic.ValidationError`; policies
      that differ only in `exclude_entries` compare unequal.
- [ ] AC2: With `exclude_entries={"visits"}`, `CatalogSnapshotCache.refresh` + `run_due` never fetch `visits`, at
      preload or on any later due pass; the other public entries are published as before.
- [ ] AC3: A catalog session under that policy registers `visits` lazily (unprotected, `_df is None`,
      catalog-confined), `seed_public_snapshot` does not adopt it, and `fetch_dataset("visits")` loads it with
      exactly one source fetch.
- [ ] AC4: An excluded entry adds nothing to `dataset_cache_hits` or `dataset_cache_misses`.
- [ ] AC5: With the default (empty) set, every existing FEAT-1034 test in the Validation Contract passes unchanged.
- [ ] AC6: `wiki/tools/data-catalog.md` documents `exclude_entries` (table row + paragraph), and
      `parrot sdd techwiki check` passes.
- [ ] No breaking change to the public API; no public symbol, file or dependency beyond §3 and §6 (the §3 Necessity
      Ladder holds).
- [ ] `ruff check` is clean on the touched files.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # verified: packages/ai-parrot/src/parrot/bots/data.py:34
from parrot.tools.dataset_manager.config import CATALOG_NAME_PATTERN  # verified: packages/ai-parrot/src/parrot/datacatalog/models.py:53
from parrot.datacatalog.models import Confidentiality  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:24
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/config.py
CATALOG_NAME_PATTERN = r"^[a-z][a-z0-9_-]{0,62}$"  # line 16

# packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py
class DatasetCachePolicy(BaseModel):  # line 30
    model_config = ConfigDict(frozen=True, extra="forbid")  # line 33
    source_revisions: dict[str, str] = Field(default_factory=dict)  # line 44
    @field_validator("source_revisions")  # line 46
    def _validate_source_revisions(cls, value: dict[str, str]) -> dict[str, str]:  # line 48

class CatalogSnapshotCache:
    def _eligible_descriptors(self, view: Any, grant: Any) -> dict[str, tuple[dict[str, Any], str, str | None]]:  # line 191
        # line 197: if payload.kind != "query_slug" or entry.confidentiality != Confidentiality.PUBLIC: continue
        # line 203: entry_id = entry.entry_id or f"name:{entry.name}"

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager:
    def _snapshot_binding_fingerprint(self, name: str, entry: DatasetEntry, cache: CatalogSnapshotCache, stored_rows: Mapping[str, Any]) -> Optional[str]:  # line 3749
        # line 3773: stored = stored_rows.get(entry_id)   (the verified CatalogEntry row; has .name)
        # line 3784-3786: policy = self.dataset_cache_policy / if policy is None: return None
        # line 3787: revision = policy.source_revisions.get(entry_id)
    def _record_catalog_adoption(self, *, hits: int, misses: int) -> None:  # line 3832 ("Count eligible entries only")
    async def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]:  # line 3842; calls _record_catalog_adoption at 3912
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:  # line 3915
    def _register_lazy_catalog_slug(self, ds: Any) -> None:  # line 3983
    async def _replay_datasources(self, datasources: Sequence[Any], *, trusted_slugs: Optional[Mapping[str, str]] = None)  # line 4024; trusted query slugs → _register_lazy_catalog_slug at 4073
    async def fetch_dataset(self, name: str, sql: Optional[str] = None, conditions: Optional[Dict[str, Any]] = None, force_refresh: bool = False) -> Dict[str, Any]:  # line 5459

# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent:
    def borrow_catalog_snapshots(self, owner: PandasAgent) -> bool:  # line 883
        # line 902: if policy is None or policy != owner._effective_cache_policy(): return False
    async def _start_catalog_snapshots(self) -> None:  # line 934
    async def _adopt_catalog_snapshots(self, manager: DatasetManager) -> None:  # line 1066
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `DatasetCachePolicy.exclude_entries` | `CatalogSnapshotCache._eligible_descriptors` | `self.policy.exclude_entries` | `catalog_snapshots.py:191` |
| `DatasetCachePolicy.exclude_entries` | `DatasetManager._snapshot_binding_fingerprint` | `self.dataset_cache_policy.exclude_entries` | `tool.py:3784` |
| excluded entry | `DatasetManager.fetch_dataset` | existing lazy load | `tool.py:5459` |

### Does NOT Exist (Anti-Hallucination)
- ~~`DatasetCachePolicy.exclude_entries`~~ or any other snapshot exclusion field — query:
  `grep -rn "exclude_entries" packages/ wiki/` returns nothing.
- ~~a per-entry snapshot flag in catalog metadata~~ — `_eligible_descriptors` reads no metadata key to decide eligibility.
- ~~`CatalogSnapshotCache.exclude()`~~ or any runtime change of the policy — the policy is frozen; a new set needs a
  new policy (process restart for an agent).

### Edit Sites (Blueprint Anchors)

Verified against: `a49780a88c` (origin/dev)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | MODIFY | `from parrot.datacatalog.models import Confidentiality` | `catalog_snapshots.py:24` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | MODIFY | `    source_revisions: dict[str, str] = Field(default_factory=dict)` | `catalog_snapshots.py:44` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | MODIFY | `            entry_id = entry.entry_id or f"name:{entry.name}"` | `catalog_snapshots.py:203` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `        revision = policy.source_revisions.get(entry_id)` | `tool.py:3787` | 1 |
| `wiki/tools/data-catalog.md` | MODIFY | `Trusted map of catalog \`entry_id\` to a revision string.` (the `source_revisions` table row) | `data-catalog.md:112` | 1 |
| `wiki/tools/data-catalog.md` | MODIFY | `**Anonymous grant semantics.**` | `data-catalog.md:123` | 1 |
| `packages/ai-parrot/tests/datacatalog/test_catalog.py` | MODIFY | `async def test_policy_and_stale_limits(monkeypatch: pytest.MonkeyPatch) -> None:` | `test_catalog.py:315` | 1 |
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | `async def test_session_provenance(monkeypatch: pytest.MonkeyPatch) -> None:` | `test_dataset_manager_catalog.py:598` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | `    async def test_catalog_session_slugs_adopt_public_snapshots(self, monkeypatch: pytest.MonkeyPatch) -> None:` | `test_dataset_refresh_sessions.py:465` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Mirror `_validate_source_revisions`: a `@field_validator` + `@classmethod` that raises `ValueError` with the
  offending value and returns an immutable copy.
- Keep both checks fail-closed and side-effect free: a `continue` in the publisher, a `return None` in the adopter.
  No logging per entry per turn.
- Match on the catalog entry name of the verified row (`entry.name` in the publisher, `stored.name` in the
  adopter), never on descriptor metadata or a session-supplied name.

### Known Risks / Gotchas
- **Typos.** A valid but wrong name excludes nothing and the entry stays preloaded. The pattern check catches case
  and dotted names only. See §8 Q1.
- **Borrowing.** Owner and borrowers must declare the same set; with different sets `borrow_catalog_snapshots`
  returns False and the borrower loads every entry privately. Agents get this for free when the policy is a class
  attribute; document it.
- **Multi-tenant exposed names** (`tenant.name`) are not catalog names; the validator rejects them, and matching uses
  `CatalogEntry.name`, which an excluded entry has in every tenant.
- **Per-session cost.** Each session that uses an excluded entry fetches it once; that is the intended trade-off.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none |

---

## Decisions

```yaml
schema_version: 1
document_id: catalog-snapshot-exclusions
entries:
  - id: exclusions-in-trusted-policy
    statement: Catalog entries kept out of the shared public snapshot cache are declared only in the trusted DatasetCachePolicy, by catalog entry name, never in catalog metadata, descriptors or a session.
    relation: constrains
    about: [tools]
    targets:
      - file:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py
    rationale: The policy is agent or host code, like source_revisions; catalog rows are edited by catalog administrators and descriptors travel to sessions.
    rejected_alternatives: [A per-entry snapshot flag in the catalog payload metadata]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**: M2 → M1 (M2 reads `DatasetCachePolicy.exclude_entries`, added by M1); M3 → M1
  (documents that field). M2 and M3 have no edge and can run concurrently once M1 is merged.
- **Shared files**: none. M1 owns `catalog_snapshots.py` and `test_catalog.py`; M2 owns `tool.py`,
  `test_dataset_manager_catalog.py` and `test_dataset_refresh_sessions.py`; M3 owns `wiki/tools/data-catalog.md`.
- **Exclusive resources**: none (no lockfile, migration or build step).
- **Cross-feature dependencies**: FEAT-1034 (merged).

---

## Consequences

<!-- decision-audit: input_digest=sha256:64661cef5605b807bd02f165d7282958c34471b9ed7730e9087adc9945df145f evaluation_digest=sha256:85e35539f229a1dde44ed132c6211f5beabfb7327b14959220e4110b90706fb9 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: data-catalog, datasets, sessions, snapshots
- Targets resolved: 1/1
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
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "data-catalog",
      "datasets",
      "sessions",
      "snapshots"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:85e35539f229a1dde44ed132c6211f5beabfb7327b14959220e4110b90706fb9",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:64661cef5605b807bd02f165d7282958c34471b9ed7730e9087adc9945df145f",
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
    "structural_revision": "sha256:c2a8c03b8d5e412bc75daf90b97dd372207cddc12f647601e4135141013d01e8",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Where to declare exclusions — *Owner: Jesus Lara*: in the trusted `DatasetCachePolicy`, by catalog entry name
  (decided 2026-12-21 when the owner asked to launch the proposed change).
- [ ] Q1. Should `CatalogSnapshotCache.refresh` log once when an excluded name matches no entry of the resolved
  public view (typo guard), or is the construction-time pattern check enough? — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Model: `—` · Status: skipped (no accepted exploration document: no brainstorm or proposal for this slug, no intake run)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/tools/data-catalog.md` — update: `exclude_entries` row in the policy table and a paragraph on excluded
    entries (lazy per session, matched by catalog entry name, equal on owner and borrowers).
- **API modules** (informational):
  - `parrot.tools.dataset_manager.catalog_snapshots`
  - `parrot.tools.dataset_manager.tool`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-21 | Jesus Lara / Claude | Initial draft, from the verizon_analyst on-demand slugs request |
