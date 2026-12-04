# TASK-6088: FilterBar v2 contract, `filterbar-v2` gate narrowing and `DataTable.columns[].dateFormat` (M1 contract + M2)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

First task of FEAT-967, the ai-parrot half of navigator-svelte FEAT-1078. It makes the full FilterBar v2
descriptor (spec §2 *Descriptor contract*) and the column date recipe (`dateFormat`, FEAT-1078 R3) part of the
catalog vocabulary **behind a closed gate**: `SCHEMA` keeps the full contract, `offered_schema` narrows it while
`filterbar-v2` is not in `ENABLED_FEATURES` (FEAT-950 D16, read at call time). With the gate closed everything
offered — schemas, instructions, guide, exported artifact and lock — stays byte-identical to the immutable
baseline captured here (AC2), so this task needs no catalog version bump.

Implements spec §3 Module 1 (contract and narrowing half; the lowering half is TASK-6089) and Module 2. It also
creates the two gate fixtures (`filterbar_v2`, `filterbar_v2_disabled`) and adds `filterbar-v2` to
`enable_all_features`, so every later task can test both gate states without depending on M5.

---

## Scope

**Ladder**: M1 — R7 · reuses `offered_schema` (`_interactions.py:310`), `render_instructions` (`:335`), shared-schema home `TONE_THRESHOLDS_SCHEMA` (`:56`) · est. ~170 LOC (shared with TASK-6089)
**Ladder**: M2 — R6 · reuses `DATATABLE_SCHEMA` `$defs.TableColumn` (`datatable.py:28`), `DATE_RECIPE_SCHEMA` (this task) · est. ~10 LOC

- **Capture the immutable baseline first**, before editing any source file: `tests/outputs/a2ui/fixtures/filterbar_gate_legacy.json`.
- Add to `_interactions.py`: `FILTERBAR_V2`, `DATE_RECIPE_PATTERN`, `DATE_RECIPE_SCHEMA`, `FORMAT_RECIPE_SCHEMA`; widen `_GATED_PROSE` to digits; add the FilterBar and DataTable narrowing branches to `offered_schema`.
- Rewrite `filterbar.py`'s schema: keep today's item verbatim as `FILTERBAR_LEGACY_ITEM_SCHEMA`; add `FILTER_CONTROLS`, `FILTERBAR_V2_BAR_PROPS`, a private v2 item schema and the full v2 `FILTERBAR_SCHEMA`; append `⟦filterbar-v2|…⟧` prose to `FILTERBAR_INSTRUCTIONS`.
- Add `dateFormat: DATE_RECIPE_SCHEMA` to `DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]` and a `⟦filterbar-v2|…⟧` sentence to `DATATABLE_INSTRUCTIONS`.
- Add the `filterbar_v2` / `filterbar_v2_disabled` fixtures to `tests/outputs/a2ui/conftest.py`; add `"filterbar-v2"` to `enable_all_features`.
- Create `tests/outputs/a2ui/catalog/test_filterbar_gate.py` with the M1/M2 tests listed in the Test Specification.

**NOT in scope**: the lowering extension (`_lower_filter`, `FilterBarComponent.lower`, `parrot_filter_*` metadata) — TASK-6089. Strip/conformance — TASK-6090/6091. Guide line and golden example — TASK-6093. Opening the gate — TASK-6098. `StructuredTableConfig`/`TableColumn` Pydantic models (`models/outputs.py:612`) are **not** changed.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | flag + recipe schemas; digit-aware `_GATED_PROSE`; FilterBar/DataTable narrowing in `offered_schema` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py` | MODIFY | legacy item kept; v2 item + bar props; full `FILTERBAR_SCHEMA`; gated instructions |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | `$defs.TableColumn.properties.dateFormat`; gated sentence |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | `filterbar_v2`, `filterbar_v2_disabled`; `enable_all_features` adds `filterbar-v2` |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/filterbar_gate_legacy.json` | CREATE | immutable closed-gate baseline (generated once, never rewritten) |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py` | CREATE | M1/M2 gate tests |

---

## Codebase Contract (Anti-Hallucination)

All anchors re-verified on `origin/dev` @ `b099654e9f` (identical to the spec's `8ed92123a6` for every a2ui path:
`git diff --stat 8ed92123a6 b099654e9f -- packages/ai-parrot/src/parrot/outputs/a2ui scripts/a2ui` is empty).
`C=` `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot._interactions import TONE_THRESHOLDS_SCHEMA, interactions_schema  # verified: C/parrot/datatable.py:25
from parrot.outputs.a2ui.catalog import register_component           # verified: C/parrot/filterbar.py:25
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree    # verified: C/parrot/filterbar.py:26
from parrot.outputs.a2ui.catalog._model import clear_model_cache     # verified: tests/outputs/a2ui/conftest.py:30
from parrot.outputs.a2ui.catalog.parrot import _interactions         # verified: tests/outputs/a2ui/conftest.py:31
from parrot.outputs.a2ui.catalog import get_component, instructions_text, list_components  # verified: C/__init__.py:211, :322, :255
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide     # verified: tests/outputs/a2ui/catalog/test_guide.py:12
from parrot.outputs.a2ui.catalog import export                       # module; render_artifact at C/export.py:372
import jsonschema                                                    # dependency; Draft202012Validator use at C/_conformance.py:553
```

### Existing Signatures to Use
```python
# C/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset()                                     # :37 (closed)
TONE_THRESHOLDS_SCHEMA: Final[dict[str, Any]] = {                                  # :56 (shared schema pieces live here)
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:      # :310 — deepcopy; KPICard / interactions / groupBy branches; `return out` :330
_GATED_PROSE = re.compile(r"⟦(!?)([a-z*-]+)\|(.*?)⟧", re.DOTALL)         # :332
def render_instructions(text: str) -> str:                                         # :335; `*` means "any feature" :344

# C/parrot/filterbar.py
FILTERBAR_SCHEMA: dict[str, Any] = {                       # :29; filters.items :36-67; items required ["column","label","options"] :66; top required ["filters"] :70
FILTERBAR_INSTRUCTIONS = (                                 # :73-80 (text ends "...with the selected value.")
class FilterBarComponent: SCHEMA = FILTERBAR_SCHEMA; INSTRUCTIONS = FILTERBAR_INSTRUCTIONS   # :127-132

# C/parrot/datatable.py
DATATABLE_SCHEMA: dict[str, Any] = derive_schema(StructuredTableConfig, ...)       # :28 — has top-level "$defs" -> "TableColumn" -> "properties" (name, type, title, format…)
DATATABLE_SCHEMA["properties"]["style"] = {                                         # :38
DATATABLE_INSTRUCTIONS = (                                                          # :125; last segment ends :136 "(`truncated` or `totalRows` present).⟧ Display-only."

# C/export.py
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, PARROT_CATALOG_VERSION   # :37 (bound into export's namespace)
def render_artifact(catalog_id: str = DEFAULT_CATALOG_ID) -> tuple[str, str]:            # :372 -> (artifact_text, lock_text), json sort_keys=True

# C/_model.py:174-185 — component_model reads _interactions.ENABLED_FEATURES at call time and builds from offered_schema
# C/__init__.py:322 — instructions_text(definition) = render_instructions(definition.instructions) for the Parrot catalog

# tests/outputs/a2ui/conftest.py
def phase1(monkeypatch):                                    # :27 — pattern for the new fixtures
def enable_all_features(monkeypatch):                       # :40; sets frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping"} :49-53

# tests/outputs/a2ui/catalog/test_conformance_props.py:269 _schema_names — backticked prose tokens must be a
# property name, enum value or const anywhere in the FULL SCHEMA (test_instructions_props_are_in_schema :294)
```

### Does NOT Exist
- ~~`filterbar-v2`, `FILTERBAR_V2`, `optionsFrom`, `boundsFrom`, `dateFormat`~~ anywhere under `outputs/a2ui/` (`grep -rn "filterbar-v2\|optionsFrom\|boundsFrom\|dateFormat" packages/ai-parrot/src/parrot/outputs/a2ui/` → empty).
- ~~`FILTERBAR_LEGACY_ITEM_SCHEMA`, `FILTER_CONTROLS`, `FILTERBAR_V2_BAR_PROPS`, `DATE_RECIPE_*`, `FORMAT_RECIPE_SCHEMA`~~ — created here.
- ~~`if`/`then`/`allOf` support in `model_from_schema`~~ (`_model.py:113`): it maps `properties`/`type`/`enum`/`items` only — keep every item key in one flat `properties` set.
- ~~A `filterbar_v2` fixture~~, ~~`tests/outputs/a2ui/fixtures/filterbar_gate_legacy.json`~~ — created here.
- ~~Runtime jsonschema validation of component props in `validate_envelope`~~ — shapes are enforced by TASK-6091's conformance check, not here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conftest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/fixtures/filterbar_gate_legacy.json", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#render_instructions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#ENABLED_FEATURES",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py#FILTERBAR_SCHEMA",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py#FILTERBAR_INSTRUCTIONS",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py#DATATABLE_SCHEMA",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py#DATATABLE_INSTRUCTIONS",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#render_artifact",
    "sym:packages/ai-parrot/tests/outputs/a2ui/conftest.py#enable_all_features"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **D16**: never mutate `FILTERBAR_SCHEMA`/`DATATABLE_SCHEMA`; `offered_schema` already deep-copies (`out`); narrow `out` only.
- **Byte identity while closed (AC2)**: after narrowing, the offered FilterBar schema must be *equal and in the same key order* as today's. So: v2 bar props are added to `properties` **after** `title`, `filters`; the `filters` entry keeps exactly `{"type": "array", "items": …}` (add nothing else there); the legacy item is today's dict, verbatim.
- **Lazy import** of `filterbar.py` inside `offered_schema` (as `_model.py:174` imports `_interactions` lazily) — `filterbar.py` imports `_interactions` indirectly via the registry; a module-level import would cycle.
- Prose: append each gated segment so that, with the gate closed, the rendered text equals today's text exactly. Backtick only names that exist in the full schema (properties, enum values, consts) — `test_instructions_props_are_in_schema[FilterBar]`/`[DataTable]` (AC7) check this. Do **not** backtick `first`/`last` or a date pattern.
- Ruff/black, 120 columns, Google docstrings on new functions.

### References in Codebase
- `C/parrot/_interactions.py:56` `TONE_THRESHOLDS_SCHEMA` — style for the shared recipe schemas.
- `tests/outputs/a2ui/conftest.py:27` `phase1` — fixture pattern (clear cache, monkeypatch, undo, clear).

---

## Implementation Blueprint

### Steps (in order)
1. **Generate the baseline before touching any source** — *why*: it must describe the closed catalog of `8ed92123a6`; once the schema changes, it can no longer be produced. Run the throwaway script below from the worktree root (keep the script in the session scratchpad, do not commit it). First confirm `git diff --stat 8ed92123a6 HEAD -- packages/ai-parrot/src/parrot/outputs/a2ui` is empty; if not, stop and report (the baseline would not be the spec's).
2. Edit `_interactions.py` (constants, regex, narrowing) — *why*: the gate is the single owner of what is offered (D16).
3. Edit `filterbar.py` (schemas, prose) and `datatable.py` (`dateFormat`, prose) — *why*: `SCHEMA` carries the full contract; only `offered_schema` hides it.
4. Add the fixtures to `conftest.py` — *why*: every gate test must declare its gate state (spec §4); later tasks reuse them.
5. Write `test_filterbar_gate.py`; run the Validation Commands.

### Baseline generator (scratchpad only, NOT committed)
```python
# run: PYTHONPATH=packages/ai-parrot/src python <scratchpad>/make_baseline.py
import json
from pathlib import Path

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401 — registers components
from parrot.outputs.a2ui.catalog import export, get_component, instructions_text, list_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, PARROT_CATALOG_VERSION
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide

defs = {d.name: d for d in list_components(DEFAULT_CATALOG_ID)}
artifact, lock = export.render_artifact()
baseline = {
    "sha": "8ed92123a6",
    "enabled_features": sorted(ix.ENABLED_FEATURES),
    "catalog_version": PARROT_CATALOG_VERSION,
    "offered_schema": {n: ix.offered_schema(n, get_component(n).definition.schema_) for n in ("FilterBar", "DataTable")},
    "instructions": {n: instructions_text(defs[n]) for n in ("FilterBar", "DataTable")},
    "guide": build_guide(),
    "artifact": artifact,
    "lock": lock,
}
Path("packages/ai-parrot/tests/outputs/a2ui/fixtures/filterbar_gate_legacy.json").write_text(
    json.dumps(baseline, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
)
```
**Why this shape**: the spec (§4 *Fixed compatibility baseline*) requires the SHA, flags, version, both offered schemas, rendered instructions, guide, artifact and lock. `sort_keys` keeps the file diff-stable; the test compares parsed values, and compares `artifact`/`lock`/`guide`/instructions as exact strings.

### `catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'TONE_THRESHOLDS_SCHEMA: Final\[dict\[str, Any\]\] = {' C/parrot/_interactions.py)
# BEFORE — insert above `TONE_THRESHOLDS_SCHEMA: Final[dict[str, Any]] = {` (verified: C/parrot/_interactions.py:56)
#: FEAT-967: the FilterBar v2 descriptor and the column date recipe (closed until the gate task opens it).
FILTERBAR_V2: Final[str] = "filterbar-v2"

#: FEAT-1078 date tokens (YYYY, YY, M, MM, D, DD, MMM) joined by 1-3 non-alphanumeric separators.
DATE_RECIPE_PATTERN: Final[str] = r"^(YYYY|YY|MMM|MM|M|DD|D)([^A-Za-z0-9]{1,3}(YYYY|YY|MMM|MM|M|DD|D))*$"

DATE_RECIPE_SCHEMA: Final[dict[str, Any]] = {
    "type": "string",
    "pattern": DATE_RECIPE_PATTERN,
    "description": "Date display/search recipe built from YYYY, YY, M, MM, D, DD, MMM, e.g. M/D/YYYY.",
}

FORMAT_RECIPE_SCHEMA: Final[dict[str, Any]] = {
    "oneOf": [
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["date"],
            "properties": {"date": DATE_RECIPE_SCHEMA},
        },
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["display"],
            "properties": {
                "display": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "type": {"type": "string"},
                        "format": {"type": "string"},
                        "ratioInUnitRange": {"type": "boolean"},
                    },
                }
            },
        },
    ]
}
```
```python
# occurrences: 1 (verified: grep -c 'if component == "DataTable" and isinstance(props.get("groupBy"), dict):' C/parrot/_interactions.py)
# AFTER — append below the two lines starting at `if component == "DataTable" and isinstance(props.get("groupBy"), dict):` (verified: :327-328), before `return out` (:330)
    if component == "FilterBar" and FILTERBAR_V2 not in ENABLED_FEATURES:
        from parrot.outputs.a2ui.catalog.parrot.filterbar import (  # local: gate read at call time, no import cycle
            FILTERBAR_LEGACY_ITEM_SCHEMA,
            FILTERBAR_V2_BAR_PROPS,
        )

        for name in FILTERBAR_V2_BAR_PROPS:
            props.pop(name, None)
        filters = props.get("filters")
        if isinstance(filters, dict):
            filters["items"] = copy.deepcopy(FILTERBAR_LEGACY_ITEM_SCHEMA)
    if component == "DataTable" and FILTERBAR_V2 not in ENABLED_FEATURES:
        column = out.get("$defs", {}).get("TableColumn", {})
        if isinstance(column.get("properties"), dict):
            column["properties"].pop("dateFormat", None)
```
```python
# occurrences: 1 (verified: grep -c '_GATED_PROSE = re.compile' C/parrot/_interactions.py) — :332
_GATED_PROSE = re.compile(r"⟦(!?)([a-z0-9*-]+)\|(.*?)⟧", re.DOTALL)
```
**Why**: the narrowing lives where FEAT-950 put every other gate decision; `render_instructions`' `[a-z*-]` class cannot match `filterbar-v2` (digit), so without the regex change the raw `⟦filterbar-v2|…⟧` delimiters would leak into the prompt. Negation (`!`) and `*` keep their meaning.

### `catalog/parrot/filterbar.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'FILTERBAR_SCHEMA: dict\[str, Any\] = {' C/parrot/filterbar.py) — replace :29-71
from typing import Any, Final   # widen the existing `from typing import Any` (:21)
from parrot.outputs.a2ui.catalog.parrot._interactions import FORMAT_RECIPE_SCHEMA  # new import

#: Today's ``filters[]`` item, verbatim (offered while ``filterbar-v2`` is closed).
FILTERBAR_LEGACY_ITEM_SCHEMA: dict[str, Any] = {
    # FILL IN: move today's item dict (filterbar.py:36-67) here byte-for-byte — same keys, order, descriptions
}

FILTER_CONTROLS: Final[tuple[str, ...]] = ("chips", "select", "checkboxes", "toggle", "dateRange", "search")
FILTERBAR_V2_BAR_PROPS: Final[tuple[str, ...]] = ("cascade", "collapsible", "targets", "summary")

_SOURCE_REF: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"source": {"type": "string"}, "column": {"type": "string"}},
    "description": "Derive from a row-complete source: `source` is a bare key, /data/<id> or /<key>/rows; {} infers it.",
}

_V2_ITEM_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["label"],
    "properties": {
        # FILL IN: ONE flat set — column, label, options (legacy option array), multiple, param, control
        # (enum FILTER_CONTROLS), optionsFrom/boundsFrom (_SOURCE_REF), sort (enum auto|alpha|numeric|
        # chronological|count|none), default ({} — typed per control in allOf), counts (bool), value (string),
        # id (string), columns (array of string, minItems 1), formats (object, additionalProperties
        # FORMAT_RECIPE_SCHEMA), placeholder (string), targets (array of string).
        # param = {source, name, from, to}, additionalProperties false, required ["source"].
    },
    "allOf": [
        # FILL IN: one if/then per row of spec §2 descriptor table — legacy (no `control`), set controls,
        # toggle, dateRange, search. "Forbidden" = `"not": {"anyOf": [{"required": [k]}, ...]}`;
        # "exactly one of options/optionsFrom" = `oneOf` of two `required`; legacy & set controls need
        # param.name and forbid param.from/to; dateRange needs param.from+to and forbids param.name.
    ],
}

FILTERBAR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "filters": {"type": "array", "items": _V2_ITEM_SCHEMA},
        "cascade": {"type": "boolean"},
        "collapsible": {"type": "boolean"},
        "targets": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "boolean"},
    },
    "required": ["filters"],
}
```
```python
# occurrences: 1 (verified: grep -c 'FILTERBAR_INSTRUCTIONS = (' C/parrot/filterbar.py) — :73; keep every existing line, append:
    "⟦filterbar-v2| Typed controls: set `control` to chips, select, checkboxes, toggle, dateRange or search. "
    # FILL IN: the v2 rules in short sentences — optionsFrom (row-complete source, never a chart's rows) vs options
    # (exactly one); toggle needs `value`; one dateRange per bar with `boundsFrom` and param {source, from, to};
    # search needs `id` and `columns`, optional `formats` {column: {date} or {display}}; bar `cascade`,
    # `collapsible`, `targets`, `summary`. Close with "⟧". Bounded by AC1/AC7 (only schema names backticked).
```
**Why**: `model_from_schema` ignores `allOf`, so a flat `properties` set keeps `component_model("FilterBar")` buildable (test below); the conditional rules are enforced by TASK-6091's jsonschema check. Keeping the legacy item as a named constant is what lets `offered_schema` restore today's schema exactly.

### `catalog/parrot/datatable.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from parrot.outputs.a2ui.catalog.parrot._interactions import' C/parrot/datatable.py) — :25
from parrot.outputs.a2ui.catalog.parrot._interactions import DATE_RECIPE_SCHEMA, TONE_THRESHOLDS_SCHEMA, interactions_schema
# occurrences: 1 (verified: grep -c 'DATATABLE_SCHEMA\["properties"\]\["style"\] = {' C/parrot/datatable.py)
# BEFORE — insert above `DATATABLE_SCHEMA["properties"]["style"] = {` (verified: :38)
# FEAT-967 (FEAT-1078 R3): column date display/search recipe; offered only with `filterbar-v2` (offered_schema).
DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["dateFormat"] = DATE_RECIPE_SCHEMA
# occurrences: 1 (verified: grep -c '(`truncated` or `totalRows` present).⟧ Display-only."' C/parrot/datatable.py) — :136
# FILL IN: insert one segment before " Display-only." e.g. "⟦filterbar-v2| A column may set `dateFormat` (M/D/YYYY-style
# recipe) for how dates display and are searched.⟧" — closed-gate text must equal today's (AC2)
```
**Why**: R3 makes `dateFormat` a column property; the Pydantic model stays untouched (spec M2), only the derived schema gains it.

### `tests/outputs/a2ui/conftest.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def enable_all_features(monkeypatch):' tests/outputs/a2ui/conftest.py) — :40
# BEFORE — insert above `@pytest.fixture` of enable_all_features (:39)
@pytest.fixture
def filterbar_v2(monkeypatch):
    """Open the filterbar-v2 gate for one test, on top of whatever is enabled (F1); clears the model cache."""
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    clear_model_cache()
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", _interactions.ENABLED_FEATURES | {"filterbar-v2"})
    yield
    monkeypatch.undo()
    clear_model_cache()


@pytest.fixture
def filterbar_v2_disabled(monkeypatch):
    """Remove only filterbar-v2 for one test; restore flags and clear the model cache on teardown."""
    # FILL IN: mirror filterbar_v2 with `_interactions.ENABLED_FEATURES - {"filterbar-v2"}`
```
```python
# in enable_all_features (:49-53): add "filterbar-v2" to the enabled set
        frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping", "filterbar-v2"},
```
**Why**: F1 — tests use a flag-enabled fixture; AC14 requires `enable_all_features` to include `filterbar-v2`. Changing a shared `conftest.py` is why this task is exclusive.

### `tests/outputs/a2ui/catalog/test_filterbar_gate.py` (CREATE)
See Test Specification below for the scaffold.

### FILL IN checklist
- [ ] `filterbar.py::FILTERBAR_LEGACY_ITEM_SCHEMA` — today's item verbatim; bounded by AC2 (baseline equality).
- [ ] `filterbar.py::_V2_ITEM_SCHEMA` properties + `allOf` — exactly spec §2's table; bounded by AC3 and `test_item_shapes_per_control`.
- [ ] `FILTERBAR_INSTRUCTIONS` / `DATATABLE_INSTRUCTIONS` gated text — bounded by AC1 (closed text unchanged) and AC7.
- [ ] `filterbar_v2_disabled` body; bounded by spec §4 fixture rules.
- [ ] Test bodies; the baseline test pins `_interactions.ENABLED_FEATURES` to `frozenset(baseline["enabled_features"])` and **`export.PARROT_CATALOG_VERSION`** (and `base.PARROT_CATALOG_VERSION`) to `baseline["catalog_version"]`, because `export.py:37` binds the version into its own namespace — needed once TASK-6098 bumps it.

---

## Acceptance Criteria

- [ ] AC1 (part): `"filterbar-v2"` is recognised; production `ENABLED_FEATURES` does not contain it; positive and negated numbered prose gates resolve in both states with no raw `⟦`/`⟧` left.
- [ ] AC2: with baseline flags/version pinned and the gate closed, offered FilterBar/DataTable schemas, rendered instructions, guide, artifact and lock equal `filterbar_gate_legacy.json`; `export --check` (existing `test_committed_artifact_is_fresh`) still passes — the committed artifact is not regenerated.
- [ ] AC3: under `filterbar_v2`, `offered_schema("FilterBar", …)` is the §2 contract (conditional `required`, `additionalProperties: false` on items, `FormatRecipe` union); `FILTERBAR_SCHEMA` is never mutated.
- [ ] AC5: `DataTable` `$defs.TableColumn.properties.dateFormat` is offered only with the gate open and carries `DATE_RECIPE_PATTERN`.
- [ ] AC7 (part): `test_instructions_props_are_in_schema[FilterBar]` and `[DataTable]` pass.
- [ ] AC14 (part): `filterbar_v2`, `filterbar_v2_disabled` exist; `enable_all_features` includes `filterbar-v2`.
- [ ] `component_model("FilterBar")` builds in both gate states; `ruff check` clean on touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/test_components_filterbar.py packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py
"""FEAT-967 — the filterbar-v2 gate: closed-state baseline, open-state contract, prose gates."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.filterbar import FILTERBAR_LEGACY_ITEM_SCHEMA, FILTERBAR_SCHEMA

BASELINE = json.loads(
    (Path(__file__).resolve().parent.parent / "fixtures" / "filterbar_gate_legacy.json").read_text(encoding="utf-8")
)


def test_filterbar_release_default():
    """Production default: the gate is closed until TASK-6098 (the only assertion TASK-6098 flips)."""
    assert "filterbar-v2" not in ix.ENABLED_FEATURES


def test_closed_contract(filterbar_v2_disabled): ...            # FILL IN: legacy item, no bar props, no dateFormat
def test_offered_off_is_byte_identical(monkeypatch): ...        # FILL IN: pin flags+version from BASELINE, compare all keys
def test_release_artifact_matches_enabled_features(): ...       # FILL IN: render_artifact() == committed artifact + lock
def test_offered_on_contract(filterbar_v2): ...                 # FILL IN: bar props, items additionalProperties False, enum, allOf; FILTERBAR_SCHEMA unchanged (deepcopy before/after)
def test_item_shapes_per_control(filterbar_v2): ...             # FILL IN: Draft202012Validator, every §2 row valid/invalid
def test_format_recipe_union(): ...                             # FILL IN: spec §4 valid/invalid recipe list
def test_instructions_follow_gate(filterbar_v2_disabled): ...   # FILL IN: closed == BASELINE instructions; reopen via monkeypatch → names control/optionsFrom/dateFormat
def test_numbered_prose_gates(monkeypatch): ...                 # FILL IN: ⟦filterbar-v2|A⟧⟦!filterbar-v2|B⟧ both states + existing `*`/negation cases
def test_component_model_builds_under_flag(filterbar_v2): ...   # FILL IN: component_model("FilterBar") in both states
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec (§2 *Descriptor contract*, §4 *Fixed compatibility baseline*); this task has no dependencies.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Generate the baseline (Step 1) **before** any source edit. Then implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-6088 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: Baseline filterbar_gate_legacy.json captured from the closed catalog before any edit; gate narrowing, v2 schema, dateFormat, fixtures and test_filterbar_gate.py (41 tests) done. Validation commands: 175 passed, 3 xfailed. Tests run via ~/.parrot/venv python with pytest from the uv archive cache (no .venv exists).

**Deviations from spec**: `enable_all_features` gains `filterbar-v2` here instead of in M5 (TASK-6093) so that only one task edits the shared `conftest.py`; the spec already places the gate fixtures in M1.
