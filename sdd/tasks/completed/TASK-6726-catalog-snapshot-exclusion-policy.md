# TASK-6726: Catalog exclusion policy and publisher skip

**Feature**: FEAT-1072 — Catalog Snapshot Exclusions
**Spec**: `sdd/specs/catalog-snapshot-exclusions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M1 and AC1–AC2. A trusted cache policy must select which public slugs the worker publishes, while maintaining the default FEAT-1034 behavior.

## Scope

**Ladder**: R6 · reuses `CATALOG_NAME_PATTERN` (packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:16) and `_validate_source_revisions` (packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:48) · est. ~14 LOC

- Add the frozen set of catalog entry names and validate using the catalog pattern.
- Skip excluded entries before computing their ID/revision; existing refresh withdrawal handles records no longer eligible.
- Add the two M1 tests in §4. Q1's optional typo log remains outside the declared edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | MODIFY | Add the policy field, validator and publisher eligibility skip. |
| `packages/ai-parrot/tests/datacatalog/test_catalog.py` | MODIFY | Add policy validation and periodic publication regression tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import re  # verified: packages/ai-parrot/src/parrot/datacatalog/models.py:5
from pydantic import BaseModel, ConfigDict, Field, field_validator  # packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:21
from parrot.tools.dataset_manager.config import CATALOG_NAME_PATTERN  # packages/ai-parrot/src/parrot/datacatalog/models.py:53
from parrot.datacatalog.models import Confidentiality  # packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:24
import pandas as pd  # packages/ai-parrot/tests/datacatalog/test_catalog.py:6
import pytest  # packages/ai-parrot/tests/datacatalog/test_catalog.py:7
from pydantic import ValidationError  # packages/ai-parrot/tests/datacatalog/test_catalog.py:8
from parrot.datacatalog.catalog import DataCatalog  # packages/ai-parrot/tests/datacatalog/test_catalog.py:10
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # packages/ai-parrot/tests/datacatalog/test_catalog.py:14
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:30–55`: `DatasetCachePolicy(BaseModel)`, `model_config = ConfigDict(frozen=True, extra="forbid")`, `source_revisions: dict[str, str] = Field(default_factory=dict)`, `_validate_source_revisions(cls, value: dict[str, str]) -> dict[str, str]`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:191`: `_eligible_descriptors(self, view: Any, grant: Any) -> dict[str, tuple[dict[str, Any], str, str | None]]`; `entry = resolved.entry` and `entry_id = entry.entry_id or f"name:{entry.name}"`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:160,359,400,428,432`: `CatalogSnapshotCache(policy: DatasetCachePolicy)`, `async refresh(self, manager: DatasetManager) -> frozenset[str]`, `async run_due(self) -> None`, `snapshot_keys(self) -> frozenset[str]`, `async close(self) -> None`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:16`: `CATALOG_NAME_PATTERN = r"^[a-z][a-z0-9_-]{0,62}$"`; `packages/ai-parrot/src/parrot/datacatalog/models.py:129` uses `re.fullmatch`.
- `packages/ai-parrot/tests/datacatalog/test_catalog.py:78,127–184`: `_saved_store(*entries: CatalogEntry) -> InMemoryCatalogStore` (async), `_FakeClock(start: float = 1_000.0)`, `_FakeClock.advance(seconds: float) -> None`, `_public_slug_entry(name: str, slug: str, *, tenant: str | None = None, source_tenant: str | None = None, permanent_filter: dict[str, object] | None = None) -> CatalogEntry`, `_snapshot_manager(catalog: DataCatalog) -> MagicMock`, `_patch_snapshot_staging(monkeypatch: pytest.MonkeyPatch, frames: dict[str, pd.DataFrame]) -> dict[str, int]`.
- `packages/ai-parrot/tests/datacatalog/test_catalog.py:315`: `async test_policy_and_stale_limits(monkeypatch: pytest.MonkeyPatch) -> None`, insertion anchor with preceding asyncio marker.

### Does NOT Exist

- `DatasetCachePolicy.exclude_entries` is new. No runtime `CatalogSnapshotCache.exclude()` or per-entry metadata flag exists. The policy is frozen.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_catalog.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#DatasetCachePolicy",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#DatasetCachePolicy._validate_source_revisions",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache._eligible_descriptors",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache.refresh",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache.run_due",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache.snapshot_keys",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache.close",
    "sym:packages/ai-parrot/src/parrot/datacatalog/models.py#CatalogEntry._validate_catalog_fields",
    "sym:packages/ai-parrot/tests/datacatalog/test_catalog.py#_saved_store",
    "sym:packages/ai-parrot/tests/datacatalog/test_catalog.py#_FakeClock",
    "sym:packages/ai-parrot/tests/datacatalog/test_catalog.py#_FakeClock.advance",
    "sym:packages/ai-parrot/tests/datacatalog/test_catalog.py#_public_slug_entry",
    "sym:packages/ai-parrot/tests/datacatalog/test_catalog.py#_snapshot_manager",
    "sym:packages/ai-parrot/tests/datacatalog/test_catalog.py#_patch_snapshot_staging",
    "sym:packages/ai-parrot/tests/datacatalog/test_catalog.py#test_policy_and_stale_limits"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6726",
  "spec_path": "sdd/specs/catalog-snapshot-exclusions.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py",
      "action": "modify",
      "expected_sha256": "26b93dfdec7ff8ebc4eff70e1a96c9db9c554ca3872516618eb67dcf2f2f5aac",
      "planned_changes": "Add the policy field, validator and publisher eligibility skip.",
      "blocks": [
        "impl-1"
      ]
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_catalog.py",
      "action": "modify",
      "expected_sha256": "a85cc7549a6510df5112967821588c1963fe6c544134f9666ec645574798cd72",
      "planned_changes": "Add policy validation and periodic publication regression tests.",
      "blocks": [
        "impl-2"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "impl-1",
    "impl-2"
  ],
  "acceptance_criteria": [
    "AC1: empty default, list normalization, invalid-name rejection and policy inequality pass.",
    "AC2: publisher never fetches excluded visits; sales publishes and refreshes normally.",
    "Existing catalog tests pass and touched Python files pass ruff."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/datacatalog/test_catalog.py",
      "-q"
    ]
  ]
}
```

## Implementation Notes

Match `CatalogEntry.name` and retain frozen model settings. The existing Pydantic coercion validates the collection before the after-validator. Use `re.fullmatch`, as the catalog does. Honor the existing implementation and do not add logging or new runtime APIs.

## Implementation Blueprint

### Steps (in order)

1. Insert the field and validator following the existing source revision pattern, because immutable equality controls sharing.
2. Insert the eligibility skip before revision lookup, because exclusion must override revision configuration.
3. Add offline tests using the fake clock and staged fetch counter, because real timing and external sources would obscure the regression.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` (MODIFY)

```python id=impl-1
# occurrences: 1 (grep -Fc 'import math' packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py, line 15)
# AFTER import math, add stdlib import in alphabetical order before time:
import re

# occurrences: 1 (grep -Fc 'from parrot.datacatalog.models import Confidentiality' packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py, line 24)
# AFTER that import:
from parrot.tools.dataset_manager.config import CATALOG_NAME_PATTERN

# occurrences: 1 (grep -Fc '    source_revisions: dict[str, str] = Field(default_factory=dict)' packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py, line 44)
# AFTER the field, before the existing source_revisions validator:
    exclude_entries: frozenset[str] = Field(default_factory=frozenset)
    """Catalog entry names excluded from shared snapshots; sessions fetch them lazily.

    Borrowers must declare the same set as the owner.
    """

    @field_validator("exclude_entries")
    @classmethod
    def _validate_exclude_entries(cls, value: frozenset[str]) -> frozenset[str]:
        """Validate catalog names and retain an immutable set.

        Raises:
            ValueError: If an entry name fails the catalog name pattern.
        """
        for name in sorted(value):
            if re.fullmatch(CATALOG_NAME_PATTERN, name) is None:
                raise ValueError(f"Invalid catalog entry name in exclude_entries: {name!r}")
        return frozenset(value)

# occurrences: 1 (grep -Fc 'Keep allowlisted public query_slug descriptors with a representable identity.' packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py, line 192)
# REPLACE the one-line _eligible_descriptors docstring:
        """Keep allowlisted public query_slug descriptors with a representable identity.

        Excluded catalog names are skipped and any obsolete record is withdrawn by refresh.
        """

# occurrences: 1 (grep -Fc '            entry_id = entry.entry_id or f"name:{entry.name}"' packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py, line 203)
# BEFORE that line, within _eligible_descriptors:
            if entry.name in self.policy.exclude_entries:
                continue
```

**Why** — The validator uses the canonical catalog pattern. Exclusion happens before revision lookup and inherits the existing refresh pruning.

### `packages/ai-parrot/tests/datacatalog/test_catalog.py` (MODIFY)

```python id=impl-2
# occurrences: 1 (grep -Fc 'async def test_policy_and_stale_limits(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot/tests/datacatalog/test_catalog.py, line 315)
# INSERT BEFORE the existing @pytest.mark.asyncio immediately above that function.
def test_policy_exclude_entries_validation() -> None:
    """Normalize exclusions, reject invalid names and include them in policy equality."""
    assert DatasetCachePolicy().exclude_entries == frozenset()
    policy = DatasetCachePolicy(exclude_entries=["visits"])
    assert isinstance(policy.exclude_entries, frozenset)
    assert policy.exclude_entries == frozenset({"visits"})
    assert policy != DatasetCachePolicy()
    for name in ("", "Visits", "tenant.visits"):
        with pytest.raises(ValidationError):
            DatasetCachePolicy(exclude_entries=[name])


@pytest.mark.asyncio
async def test_excluded_entries_are_never_published(monkeypatch: pytest.MonkeyPatch) -> None:
    """Excluded entries are never loaded during preload or subsequent refreshes."""
    frames = {"sales": pd.DataFrame({"amount": [10]}), "visits": pd.DataFrame({"count": [3]})}
    fetches = _patch_snapshot_staging(monkeypatch, frames)
    store = await _saved_store(_public_slug_entry("sales", "sales"), _public_slug_entry("visits", "visits"))
    manager = _snapshot_manager(DataCatalog(store))
    cache = CatalogSnapshotCache(DatasetCachePolicy(enabled=True, refresh_interval=10, exclude_entries={"visits"}))
    clock = _FakeClock()
    cache._clock = clock
    try:
        await cache.refresh(manager)
        await cache.run_due()
        assert fetches == {"sales": 1, "visits": 0}
        assert len(cache.snapshot_keys()) == 1
        clock.advance(11)
        await cache.run_due()
        assert fetches == {"sales": 2, "visits": 0}
        assert len(cache.snapshot_keys()) == 1
    finally:
        await cache.close()
```

**Why** — The fake clock exercises a genuinely due refresh and the fetch counts prove exclusion at both stages.

### FILL IN checklist

- [ ] Apply the verified inserts with their surrounding context, confirm all tests and acceptance criteria, and resolve any formatting/import-order issues within the declared files.

## Acceptance Criteria

- [ ] AC1: empty default, list normalization, invalid-name rejection and policy inequality pass.
- [ ] AC2: publisher never fetches excluded visits; sales publishes and refreshes normally.
- [ ] Existing catalog tests pass and touched Python files pass ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_catalog.py -q`

## Test Specification

Run the two inserted tests and the existing file; no new fixtures.

## Agent Instructions

1. Work in the feature worktree provisioned by `sdd-start`; read the spec and verify dependencies in `sdd/tasks/index/catalog-snapshot-exclusions.json`.
2. Reverify imports, signatures, anchor counts and delegation hashes before implementing. Refresh the contract if required.
3. Mark the task in progress via the SDD workflow, implement the blueprint and run the validation commands. Run `ruff check` on touched Python files.
4. Commit only declared implementation files. Finalize using `parrot sdd task finalize` with actual completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6726
- Feature: catalog-snapshot-exclusions
- Implementation SHA: 63ebb1e4b3d82d1808907c19d91a5f3438fb85cf
- Closed at (UTC): 2026-12-21T22:12:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Added DatasetCachePolicy.exclude_entries, its validator and the publisher skip. Also passed the required frame_safe field in the existing test_policy_and_stale_limits (outside the blueprint, same listed file). Lint: 1 residual finding reported, not fixed. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 276s · Tokens: n/a |
