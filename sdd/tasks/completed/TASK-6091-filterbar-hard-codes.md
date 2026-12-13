# TASK-6091: FilterBar hard codes — `_is_opted_in`, `_check_filterbar` and the eight codes (M3, hard half)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6090
**Assigned-to**: unassigned

---

## Context

With the gate open, a bad FilterBar descriptor must go back through the producer's repair loop instead of
reaching the renderer and degrading to a disabled field (FEAT-1078 §2). This task adds the eight FilterBar codes
to `base.py` and the hard checks the validator can prove from the components alone: `FILTER_CONTROL_UNKNOWN`,
`FILTER_SHAPE_INVALID`, `FILTER_KEY_DUPLICATE`, `FILTERBAR_DATE_RANGE_DUPLICATE`, `FILTER_TARGET_UNKNOWN`.
The three data-model codes (`FILTER_SOURCE_AMBIGUOUS`, `FILTER_COLUMN_ABSENT`, `FILTER_DATE_RANGE_SOURCE`) are
defined here and raised by TASK-6092. Every hard code applies **only** with `filterbar-v2` enabled **and** to an
opted-in bar (Decisions `filterbar-hard-codes-opted-in-only`, Q1 resolved). Spec §2 *Validator codes*, §3
Module 3, AC8–AC10.

---

## Scope

**Ladder**: M3 — R7 · reuses `_check_targets` pattern (`_conformance.py:438`), `Draft202012Validator` (`:553`), `_CROSS_COMPONENT_CODES` (`:398`), codes block (`base.py:106-142`) · est. ~190 LOC (shared with TASK-6090)

- Add the eight code constants to `base.py` after `AGGREGATE_INVALID` (`:140`), each with a `#: [hard] …` comment as in the FEAT-950 block.
- Add `_is_opted_in(bar)` (spec §2 rule; `summary` alone is not a trigger).
- Add `_check_filterbar(comp, by_id, *, complete)` returning `_hard(...)` dicts; never raises on malformed input.
- Call it from `validate_components` beside the KPICard aggregate hook (`:891`), gated on `_ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES` and an opted-in bar.
- Add `FILTER_TARGET_UNKNOWN` to `_CROSS_COMPONENT_CODES` (re-checked for unchanged bars on partial updates, AC10).
- Append the hard-code tests to `test_conformance_filterbar.py`.

**NOT in scope**: data-model/source checks and date-range params (TASK-6092); soft passes (TASK-6090, already done).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | eight `FILTER*` codes |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | imports, `_is_opted_in`, `_check_filterbar`, cross-component code, hook |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py` | MODIFY | hard-code tests |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`. `C=` `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import _CATALOG, _child_ids, resolve_catalog   # verified: C/_conformance.py:22
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID                  # verified: C/_conformance.py:26 (block :23-45)
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix              # verified: C/_conformance.py:47
from parrot.outputs.a2ui.catalog.parrot._interactions import offered_schema      # verified: C/_conformance.py:48-60 (import list)
import jsonschema                                                                # verified: C/_conformance.py:20
# created earlier: _ix.FILTERBAR_V2 (TASK-6088); parrot.outputs.a2ui.catalog.parrot.filterbar.FILTER_CONTROLS (TASK-6088)
```

### Existing Signatures to Use
```python
# C/base.py
AGGREGATE_INVALID = "AGGREGATE_INVALID"                          # :140 (preceded by `#: [hard] ...` comment :139)
VALIDATION_CONTEXT_INCOMPLETE = "VALIDATION_CONTEXT_INCOMPLETE"  # :142
# C/_conformance.py
_CROSS_COMPONENT_CODES: Final[frozenset[str]] = frozenset(       # :398-400
    {INTERACTION_TARGET_DANGLING, INTERACTION_TARGET_TYPE, AGGREGATE_SOURCE_DANGLING}
)
def _hard(code: str, message: str, path: str | None) -> dict[str, Any]:   # :403 → {code, message, path, severity: "hard"}
def _check_targets(call, args, by_id, *, complete, owner) -> list[dict]  # :438 — dangling only when `complete`; type check always
errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(args), key=lambda e: [str(p) for p in e.path])  # :552-555 pattern
def validate_components(components, *, origin, surface_catalog_id, is_update=False, existing_components=None,
                        props_mode="report", allow_interactions=True, data_model=None) -> list[dict]   # :810
    complete = not (is_update and existing_components is None)          # :857
    dicts = {c.id: _to_dict(c) for c in merged}                         # :858 — ORIGINAL (unstripped) dicts
        if data.get("component") == "KPICard" and "cross-filter" in _ix.ENABLED_FEATURES:   # :891
            found = found + _check_aggregate(data, dicts, data_model, complete=complete)  # :892
        if not is_incoming:  # unchanged components: only cross-component facts a patch can break   # :893
```

### Does NOT Exist
- ~~Any `FILTER_*` code besides `FILTER_PARAM_UNKNOWN_SOURCE` / `FILTER_PARAM_UNDECLARED`~~ (those live in `C/__init__.py:521-523`, not in `base.py`).
- ~~`_check_filterbar`, `_is_opted_in`~~ — created here.
- ~~Runtime jsonschema validation of component props~~ — `_check_filterbar` is the first one for FilterBar items.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#validate_components",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_hard",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_CROSS_COMPONENT_CODES",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_targets"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Soft before hard**: `dicts[...]` are the unstripped components, so `_check_filterbar` removes item keys not in the offered item `properties` before validating each item (an unknown key is never `FILTER_SHAPE_INVALID`, AC9).
- An item whose `control` is a string outside `FILTER_CONTROLS` gets `FILTER_CONTROL_UNKNOWN` and is **not** shape-checked (one issue per cause). A non-string `control` is a shape error.
- `FILTER_KEY_DUPLICATE`: set/range/toggle filters (legacy items included) keyed by `column`; searches keyed by `id`; ignore non-string keys.
- `FILTER_TARGET_UNKNOWN`: bar `targets` and every search item's `targets`; a missing id only when `complete`; an existing id whose component is not `Chart`/`DataTable`/`KPICard`/`Map` always.
- Paths: `f"{owner}/filters.{i}"` for item findings, `owner` for bar findings. Trust boundary: type-check every value; never raise.
- Lazy import `FILTER_CONTROLS` from `filterbar.py` inside the function (same cycle reason as `offered_schema`).

---

## Implementation Blueprint

### Steps (in order)
1. Add the codes to `base.py` — *why*: every FEAT-950 conformance code lives in that block with its severity.
2. Import them into `_conformance.py`; extend `_CROSS_COMPONENT_CODES` — *why*: AC10 (partial updates).
3. Add `_is_opted_in` and `_check_filterbar` near `_check_aggregate` — *why*: same family of hard checks.
4. Wire the hook; add tests; run the Validation Commands.

### `catalog/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'AGGREGATE_INVALID = "AGGREGATE_INVALID"' C/base.py)
# AFTER — insert below `AGGREGATE_INVALID = "AGGREGATE_INVALID"` (verified: C/base.py:140)
# FEAT-967 — FilterBar v2 codes; raised only with `filterbar-v2` enabled, on opted-in bars.
#: [hard] ``filters[i].control`` is a string outside the control enum.
FILTER_CONTROL_UNKNOWN = "FILTER_CONTROL_UNKNOWN"
#: [hard] A filter fails its control's item schema (ai-parrot only; the renderer degrades it).
FILTER_SHAPE_INVALID = "FILTER_SHAPE_INVALID"
#: [hard] Two filters of one bar share a key (``column``; ``id`` for searches).
FILTER_KEY_DUPLICATE = "FILTER_KEY_DUPLICATE"
#: [hard] More than one ``dateRange`` in a bar.
FILTERBAR_DATE_RANGE_DUPLICATE = "FILTERBAR_DATE_RANGE_DUPLICATE"
#: [hard, cross-component] A bar/search ``targets`` id is absent or not a Chart/DataTable/KPICard/Map.
FILTER_TARGET_UNKNOWN = "FILTER_TARGET_UNKNOWN"
#: [hard] Source inference proves two or more eligible row sets carry the column.
FILTER_SOURCE_AMBIGUOUS = "FILTER_SOURCE_AMBIGUOUS"
#: [hard] The resolved non-empty inline row list carries no such column.
FILTER_COLUMN_ABSENT = "FILTER_COLUMN_ABSENT"
#: [hard] A ``dateRange`` source is a derived or ``transform.python`` linked source.
FILTER_DATE_RANGE_SOURCE = "FILTER_DATE_RANGE_SOURCE"
```

### `catalog/_conformance.py` (MODIFY)
```python
# import block (:23-45): add FILTER_CONTROL_UNKNOWN, FILTER_KEY_DUPLICATE, FILTER_SHAPE_INVALID,
#   FILTER_TARGET_UNKNOWN, FILTERBAR_DATE_RANGE_DUPLICATE in alphabetical position.
# occurrences: 1 (verified: grep -c '_CROSS_COMPONENT_CODES: Final\[frozenset\[str\]\] = frozenset(' C/_conformance.py) — :398-400
_CROSS_COMPONENT_CODES: Final[frozenset[str]] = frozenset(
    {INTERACTION_TARGET_DANGLING, INTERACTION_TARGET_TYPE, AGGREGATE_SOURCE_DANGLING, FILTER_TARGET_UNKNOWN}
)
_FILTER_TARGET_TYPES: Final[frozenset[str]] = frozenset({"Chart", "DataTable", "KPICard", "Map"})


def _is_opted_in(bar: Mapping[str, Any]) -> bool:
    """FEAT-1078 §2 opted-in rule: a filter with ``control``/``optionsFrom``/``boundsFrom``/``default``, or the bar
    sets ``cascade``/``collapsible``/``targets``. ``summary`` alone is not a trigger."""
    # FILL IN: same rule as filterbar._bar_opted_in (TASK-6089); type-check `filters` and each item


def _check_filterbar(
    comp: dict[str, Any], by_id: Mapping[str, dict[str, Any]], *, complete: bool
) -> list[dict[str, Any]]:
    """Hard findings for one opted-in FilterBar with ``filterbar-v2`` enabled.

    Trust boundary: agent output — every value is type-checked before use; never raises.
    """
    from parrot.outputs.a2ui.catalog.parrot.filterbar import FILTER_CONTROLS  # local: avoids an import cycle

    owner = str(comp.get("id"))
    entry = _CATALOG.get((DEFAULT_CATALOG_ID, "FilterBar"))
    if entry is None:
        return []
    schema = offered_schema("FilterBar", entry.definition.schema_)
    item_schema = ((schema.get("properties") or {}).get("filters") or {}).get("items") or {}
    allowed = item_schema.get("properties") or {}
    validator = jsonschema.Draft202012Validator(item_schema)
    issues: list[dict[str, Any]] = []
    filters = comp.get("filters") if isinstance(comp.get("filters"), list) else []
    # FILL IN: per item i (dicts only): cleaned = {k: v for k in item if k in allowed};
    #   control str ∉ FILTER_CONTROLS → FILTER_CONTROL_UNKNOWN; else first jsonschema error (sorted as :552) →
    #   FILTER_SHAPE_INVALID with message "<path>: <e.message[:120]>" — path f"{owner}/filters.{i}".
    # FILL IN: FILTER_KEY_DUPLICATE (column / search id), FILTERBAR_DATE_RANGE_DUPLICATE (>1 dateRange).
    # FILL IN: FILTER_TARGET_UNKNOWN for bar targets and search-item targets; dangling only when `complete`;
    #   wrong type when by_id[target]["component"] ∉ _FILTER_TARGET_TYPES.
    return issues
```
```python
# occurrences: 1 (verified: grep -c 'if data.get("component") == "KPICard" and "cross-filter" in _ix.ENABLED_FEATURES:' C/_conformance.py)
# AFTER — insert below the two lines starting at that anchor (verified: C/_conformance.py:891-892), above `if not is_incoming:` (:893)
        if (
            data.get("component") == "FilterBar"
            and _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES
            and _is_opted_in(data)
        ):
            found = found + _check_filterbar(data, dicts, complete=complete)
```
**Why**: the hook position means unchanged (existing) bars are re-checked only for `FILTER_TARGET_UNKNOWN`
(the `_CROSS_COMPONENT_CODES` filter right below), exactly as `INTERACTION_TARGET_DANGLING` (AC10).

### FILL IN checklist
- [ ] `_is_opted_in` body; bounded by spec §2 *Opted-in bar*.
- [ ] `_check_filterbar` per-item, per-bar and target branches; bounded by spec §2 table rows 4–8 and AC8–AC10.
- [ ] Tests below.

---

## Acceptance Criteria

- [ ] AC8: with the gate open, each of `FILTER_CONTROL_UNKNOWN`, `FILTER_SHAPE_INVALID`, `FILTER_KEY_DUPLICATE`, `FILTERBAR_DATE_RANGE_DUPLICATE`, `FILTER_TARGET_UNKNOWN` is raised for its case and only on opted-in bars; legacy bars raise nothing new in either state.
- [ ] AC9: an unknown item key is never `FILTER_SHAPE_INVALID`.
- [ ] AC10: a partial update without a snapshot never raises dangling `FILTER_TARGET_UNKNOWN`; an unchanged bar is re-checked only for it.
- [ ] With the gate closed no `FILTER_*` hard code is raised; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_callsites.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

```python
# append to packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py

def _codes(components, **kw):
    issues = validate_components(components, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, **kw)
    return [i["code"] for i in issues if i["severity"] == "hard"]


def test_hard_codes(filterbar_v2):
    # FILL IN: one case each — control "slider" → FILTER_CONTROL_UNKNOWN; select with options AND optionsFrom →
    # FILTER_SHAPE_INVALID; toggle + select on column "status" → FILTER_KEY_DUPLICATE; two searches with one id →
    # FILTER_KEY_DUPLICATE; two dateRange → FILTERBAR_DATE_RANGE_DUPLICATE; targets ["nope"] → FILTER_TARGET_UNKNOWN;
    # targets naming a Text → FILTER_TARGET_UNKNOWN; is_update=True without existing_components → no dangling.
    ...


def test_legacy_bar_untouched(filterbar_v2):
    # FILL IN: two legacy filters on one column → no FILTER_* code; summary False alone keeps the bar legacy.
    ...


def test_hard_codes_off(filterbar_v2_disabled):
    # FILL IN: the test_hard_codes inputs raise no FILTER_* hard code (only soft UNKNOWN_PROP strips).
    ...
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec; check TASK-6090 is `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-6091 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: Eight FILTER* codes in base.py; _is_opted_in/_check_filterbar hard checks wired in validate_components (gate open + opted-in bars only); FILTER_TARGET_UNKNOWN is cross-component. 75 passed. Pre-existing ruff B007 in _conformance.py untouched.

**Deviations from spec**: none
