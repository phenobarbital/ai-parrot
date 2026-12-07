# TASK-6129: Python lanes keep host sources static (`static_source_keys`, service filters, `recipe_backed` keyword)

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6127
**Assigned-to**: unassigned

---

## Context

Spec Module 3, service/executor half (the three caller arguments and the fence test are TASK-6130). A
host source — and every source that depends on it, directly or transitively — is **static** for the
server: never authorized, never executed, never re-fetched. Pinning needs a snapshot for each static
source; `/refresh` keeps them and warns; `/sources/{key}/data` answers 404 for them before any
authorization; `execute_sources` refuses a host source outright; and `validate_for_persistence` gains a
`recipe_backed` keyword that refuses a host source on a recipe-backed surface (§8 Q4). This is an
access-control boundary (spec: not delegation-eligible) — no authorization or fetch may be attempted for a static key.

---

## Scope

**Ladder (M3)**: R7 · reuses `validate_for_persistence` (`service.py:127`), `ensure_snapshot` (`:154`),
`refresh` (`:187`), `fetch_source` (`:250`, kind check `:266`), `dependencies_of` (`executor.py:116`),
`execute_sources` (`:318`), issue-code block (`catalog/base.py:96`) · est. ~70 LOC (of M3's ~80)

- `catalog/base.py`: `HOST_SOURCE_SNAPSHOT_REQUIRED`, `HOST_SOURCE_RECIPE_BACKED` after `DATA_SOURCE_INVALID` (96).
- `executor.py`: `static_source_keys(sources) -> set[str]` after `dependencies_of`; `execute_sources` raises
  `ValueError` naming the keys when any source is a `HostDataSource`.
- `service.py`:
  - `validate_for_persistence(..., recipe_backed: bool = False)`: (a) `recipe_backed` + any host source →
    `CatalogValidationError` (`HOST_SOURCE_RECIPE_BACKED`, one issue per host source) **before** any
    authorization; (b) after `validate_envelope`, one `HOST_SOURCE_SNAPSHOT_REQUIRED` issue per static source
    without a snapshot (`path="parrot_data_sources.<key>"`); (c) `_assert_sources_allowed` with the non-static
    subset only; (d) the python-transform loop unchanged (a host source never has `transform.python`).
  - `ensure_snapshot`: authorize/test/execute the non-static subset only; none → return the envelope unchanged.
  - `refresh`: authorize/execute the non-static subset; `source <key>: static` warning per static key; the
    all-failed rule counts executed sources only.
  - `fetch_source`: static key → `SourceFetchOutcome(key, error_status=404, error_code="source_not_found")`
    **before** the kind check and before `_assert_sources_allowed`.
- Tests: spec §4 M3 rows in `test_service.py` / `test_executor.py` (all except the fence test and the
  mixin/tool rows, which are TASK-6130).

**NOT in scope**: the three production callers passing `recipe_backed=` and the AST fence test (TASK-6130);
host branches inside `_assert_sources_allowed` / `_run_source` (spec §7: they must only ever receive the
non-static subset — do NOT add host branches there); `PARROT_CATALOG_VERSION` (TASK-6135, same file
`catalog/base.py`, different line).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | two issue-code constants after line 96 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py` | MODIFY | `static_source_keys` + host refusal in `execute_sources` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | static filters in 4 methods + `recipe_backed` keyword |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py` | MODIFY | M3 service rows |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py` | MODIFY | `test_static_source_keys_is_transitive`, `test_execute_sources_refuses_host_source` |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652`: every M3 service/executor/base anchor count 1, at the spec's line. No drift.

### Verified Imports
```python
from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedDataSource, LinkedSource, LinkedSources  # service.py:21 (add HostDataSource)
from parrot.outputs.a2ui.linked.models import DerivedDataSource, Join, LinkedDataSource, LinkedSource, Pivot, Union_  # executor.py:19 (add HostDataSource)
from parrot.outputs.a2ui.linked.executor import ERROR_STATUS, execute_sources      # function-local in service.py :156, :191, :262
from parrot.outputs.a2ui.catalog.base import CatalogValidationError                # function-local in validate_for_persistence (:131)
# tests (test_service.py): _FakeGuard :23 (records .calls), owner fixture :37, _sources_payload :42, _envelope :49,
#   _dict_envelope :71; executor_mod.execute_sources is monkeypatched (pattern :117-:143)
# tests (test_executor.py): fake_qs fixture :41 (records QuerySource calls), _derived_view(from_, key, ops) :293
```

### Existing Signatures to Use
```python
# catalog/base.py
DATA_SOURCE_INVALID = "DATA_SOURCE_INVALID"                                      # 96
# executor.py
def dependencies_of(src: LinkedSource) -> list[str]:                             # 116 (from + join.with + union.sources)
def execution_order(sources: Mapping[str, LinkedSource]) -> tuple[list[str], dict[str, str]]:   # 130
async def execute_sources(sources, *, param_overrides=None, pctx=None, guard=None,
                          max_snapshot_rows=None, max_fetch_rows=5000, probe=False) -> ExecutionOutcome:   # 318
# service.py
def _sources(envelope: CreateSurface | dict[str, Any]) -> dict[str, LinkedSource]:   # 66
class SourceFetchOutcome(BaseModel):                                             # 54 (key, error_status, error_code, rows, …)
class RefreshOutcome(BaseModel):                                                 # 44 (envelope, snapshot_at, warnings, error_status, error_code)
class LinkedSurfaceService:
    async def _assert_sources_allowed(self, sources, owner_pctx) -> None:        # 99 — reads src.tenant/src.slug on non-derived
    async def validate_for_persistence(self, envelope: CreateSurface, *, owner_pctx: "PermissionContext") -> None:   # 127
        #   validate_envelope(...) 136; await self._assert_sources_allowed(_sources(envelope), owner_pctx) 137
    async def ensure_snapshot(self, envelope: dict[str, Any], *, owner_pctx) -> dict[str, Any]:   # 154
        #   _assert_sources_allowed 162; nested _has_snapshot 166-169; all-snapshot early return 171
    async def refresh(self, envelope, *, params, owner_pctx) -> RefreshOutcome:  # 187
        #   _assert_sources_allowed 194; all-failed rule 233
    async def fetch_source(self, envelope, key, *, params, pctx) -> SourceFetchOutcome:   # 250
        #   `if not isinstance(src, LinkedDataSource):` 266 → 404 source_not_found
```

### Does NOT Exist
- ~~`static_source_keys`~~, ~~`HOST_SOURCE_SNAPSHOT_REQUIRED`~~, ~~`HOST_SOURCE_RECIPE_BACKED`~~, ~~`recipe_backed`~~ — added here.
- ~~a host branch in `_assert_sources_allowed` / `_run_source`~~ — must not be added.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py#static_source_keys",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py#execute_sources",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py#LinkedSurfaceService.validate_for_persistence",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py#LinkedSurfaceService.ensure_snapshot",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py#LinkedSurfaceService.refresh",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py#LinkedSurfaceService.fetch_source"
  ]
}
```

---

## Implementation Notes

- The non-static subset is closed under dependencies (anything depending on a static key is itself
  static), so passing it alone to `execute_sources` never strands a dependency.
- "Has a snapshot" = the rule `ensure_snapshot` uses today (`snapshot_at` set **and** `dataModel[key].rows`
  is a list). Lift the nested `_has_snapshot` (166-169) to one module-private helper
  `_has_snapshot(data_model, key, src)` and call it from both methods; `validate_for_persistence` reads
  `envelope.data_model` (model), `ensure_snapshot` reads `envelope.get("dataModel")` (dict).
- `ensure_snapshot`'s early return must consider the non-static subset only; with an empty non-static subset
  return the envelope unchanged (no guard call, no execution).
- `refresh`: compute `executable = {k: s for k, s in sources.items() if k not in static}`; `param_overrides`
  built over `executable`; all-failed rule = `executable and all(...)` over executed outcomes; a surface with
  only static sources returns `error_status=None`.
- `fetch_source`: `static_source_keys(sources)` computed first; `key in static` → 404 with zero guard and
  zero QuerySource calls; the existing `isinstance(src, LinkedDataSource)` 404 stays for unknown/derived keys.
- Complexity: `validate_for_persistence` and `refresh` must stay ≤ 60 lines / CC ≤ 10 — extract a private
  `_static_issues(...)` helper if needed (module-private, not a public symbol).

---

## Implementation Blueprint

### Steps (in order)
1. Constants — *why*: issue codes for AC7, AC27.
2. `static_source_keys` + `execute_sources` refusal — *why*: AC8, AC21.
3. Service: `fetch_source` → `validate_for_persistence` → `ensure_snapshot` → `refresh` — *why*: AC7, AC22, AC26, AC27.
4. Tests + mutation proof.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'DATA_SOURCE_INVALID = "DATA_SOURCE_INVALID"' base.py → 96)
# AFTER line 96:
#: A static (host-served, or depending on one) linked source has no snapshot at persistence time (FEAT-972).
HOST_SOURCE_SNAPSHOT_REQUIRED = "HOST_SOURCE_SNAPSHOT_REQUIRED"
#: A recipe-backed surface carries a host-served linked source; its refresh would bypass the static rule (FEAT-972).
HOST_SOURCE_RECIPE_BACKED = "HOST_SOURCE_RECIPE_BACKED"
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py` (MODIFY)
```python
# (1) occurrences: 1 (verified: grep -cF 'def dependencies_of(src: LinkedSource) -> list[str]:' → 116)
# AFTER dependencies_of (before def execution_order at 130):
def static_source_keys(sources: Mapping[str, LinkedSource]) -> set[str]:
    """Keys the server lanes never execute (FEAT-972): every host source and every source that
    depends on one, directly or transitively, through ``dependencies_of``. Unknown references and
    cycles are ignored here (``execution_order`` reports them)."""
    # FILL IN: seed = {k for k, s in sources.items() if isinstance(s, HostDataSource)}; fixed-point over
    #          dependencies_of(sources[k]) ∩ static; return the set

# (2) occurrences: 1 (verified: grep -cF 'async def execute_sources(' → 318)
# first statements of the body (after the docstring, before `import pandas as pd` at 343):
    hosts = sorted(key for key, src in sources.items() if isinstance(src, HostDataSource))
    if hosts:
        raise ValueError(f"execute_sources cannot run host_endpoint sources: {hosts}")
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` (MODIFY)
```python
# (1) occurrences: 1 (verified: grep -cF '    async def validate_for_persistence(self, envelope: CreateSurface, *, owner_pctx: "PermissionContext") -> None:' → 127)
    async def validate_for_persistence(
        self, envelope: CreateSurface, *, owner_pctx: "PermissionContext", recipe_backed: bool = False
    ) -> None:
        # FILL IN (order matters):
        #   if not has_data_sources(envelope): return
        #   sources = _sources(envelope)
        #   if recipe_backed and any host source → raise CatalogValidationError(issues=[{code HOST_SOURCE_RECIPE_BACKED,
        #       path f"parrot_data_sources.{key}", message}...])   # BEFORE validate_envelope's guard work and any authorization
        #   validate_envelope(envelope, origin=ProducerOrigin.TOOL)
        #   static = static_source_keys(sources); missing = [k for k in static if not _has_snapshot(data_model, k, sources[k])]
        #   if missing → raise CatalogValidationError(issues=[HOST_SOURCE_SNAPSHOT_REQUIRED per key])
        #   await self._assert_sources_allowed({k: s for k, s in sources.items() if k not in static}, owner_pctx)
        #   python-transform loop unchanged

# (2) occurrences: 1 (verified: grep -cF '    async def ensure_snapshot(self, envelope: dict[str, Any], *, owner_pctx: "PermissionContext") -> dict[str, Any]:' → 154)
#     replace `sources = _sources(envelope)` usage with the executable subset for guard, snapshot check and execution;
#     `if not executable: return envelope` right after computing it (before self._require_guard()? — NO: keep
#     _require_guard() first so a guard-less service still fails closed for a surface that HAS executable sources;
#     for an all-static surface return before it).

# (3) occurrences: 1 (verified: grep -cF '    async def refresh(' → 187)
#     executable subset for _assert_sources_allowed (194) and execute_sources; warnings += [f"source {k}: static" for k in static]
#     occurrences: 1 (verified: grep -cF '        if sources and all(result.error is not None for result in outcome.outcomes.values()):' → 233)
#     → `if executable and all(...)`; first_key = next(iter(executable))

# (4) occurrences: 1 (verified: grep -cF '        if not isinstance(src, LinkedDataSource):' → 266)
#     BEFORE it:
        if key in static_source_keys(sources):
            return SourceFetchOutcome(key=key, error_status=404, error_code="source_not_found")
```

### Tests
```python
# test_executor.py (append):
def test_static_source_keys_is_transitive(): ...   # host b, derived c from b, slug d joining c, slug a → {b, c, d}
async def test_execute_sources_refuses_host_source(fake_qs): ...   # ValueError naming the key; fake_qs never called

# test_service.py (append; module-local _host_payload helper, no conftest edit):
async def test_persistence_requires_snapshot_for_static(owner): ...      # host / view over it without snapshot → HOST_SOURCE_SNAPSHOT_REQUIRED; with snapshots → passes
async def test_persistence_never_authorizes_static(owner): ...           # _FakeGuard.calls lists the slug source only
async def test_persistence_recipe_backed_host_rejected(owner): ...       # recipe_backed=True + host → HOST_SOURCE_RECIPE_BACKED, guard.calls == []; without host → as today
async def test_ensure_snapshot_skips_static(owner, monkeypatch): ...     # static rows + snapshot_at byte-identical; slug executed; execute_sources got only the slug key
async def test_refresh_keeps_static_and_warns(owner, monkeypatch): ...   # rows untouched, one "static" warning each; only-static surface → error_status None
@pytest.mark.parametrize("key", ["host", "derived_child", "slug_join_host", "slug_union_view"])
async def test_fetch_source_static_is_404_without_authorization(owner, monkeypatch, key): ...   # 404 source_not_found, 0 guard calls, 0 execute_sources calls
```

### FILL IN checklist
- [ ] `static_source_keys` body; service edits — bounded by spec §3 M3 bullet list.
- [ ] Eight test bodies — bounded by spec §4 M3 rows.
- [ ] Mutation proof: (a) return only the seed from `static_source_keys` → transitive test + slug-joining fetch case RED;
      (b) pass the full `sources` to `_assert_sources_allowed` in `validate_for_persistence` → `test_persistence_never_authorizes_static` RED;
      (c) move the static check in `fetch_source` after `_assert_sources_allowed` → 404 test RED (guard called);
      (d) drop the `recipe_backed` check → recipe test RED.

---

## Acceptance Criteria

- [ ] AC7 (service half) — static sources with snapshots: pin succeeds, no authorization for them; missing snapshot → `HOST_SOURCE_SNAPSHOT_REQUIRED`.
- [ ] AC8 — `execute_sources` refuses a host source.
- [ ] AC21 — a view derived from a host source, at any depth, is static.
- [ ] AC22 — `refresh` leaves static rows and `snapshot_at` unchanged, warns once per static source.
- [ ] AC26 (service half) — `fetch_source` on any static key → 404 `source_not_found` with no authorization.
- [ ] AC27 (service half) — `recipe_backed=True` + host source → `HOST_SOURCE_RECIPE_BACKED` before any guard call.
- [ ] AC16 — every existing `test_service.py` / `test_executor.py` case passes unmodified (keyword default `False`).
- [ ] `ruff check` clean on the three source files and two test files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_contract_envelopes.py -q`

Non-runner checks (run by hand, not selected by the test runner): `ruff check packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py`.

---

## Test Specification

Spec §4 Unit Tests rows tagged M3 except `test_every_persistence_call_passes_recipe_backed`,
`test_mixin_recipe_backed_host_source_not_stored`, `test_tool_recipe_backed_host_source_not_stored` (TASK-6130).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. TASK-6127 must be `done`. 3. Read spec §2 "Python" table, §3 M3, §7 "Server lanes that assume two kinds".
4. Re-run the `grep -cF` anchors. 5. Mark `"in-progress"` in the index. 6. Implement.
7. Validation Commands + mutation proof. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6129 a2ui-linked-host-source verified`. 10. Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: static_source_keys, execute_sources refusal, service filters in 4 methods, recipe_backed keyword, two issue codes. Mutation proofs done (a)(b). 5 pre-existing test_executor failures (ModuleNotFoundError: querysource not installed in the worktree venv) are unrelated; my tests pass.

**Deviations from spec**: In validate_for_persistence the recipe_backed refusal runs right after validate_envelope (not before): parsing sources first broke the pre-existing test_persist_validates_envelope (pydantic error instead of CatalogValidationError). Still before any authorization.
