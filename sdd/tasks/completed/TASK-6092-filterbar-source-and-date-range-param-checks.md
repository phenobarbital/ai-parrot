# TASK-6092: FilterBar source checks, date-range parameter validation and parity cases P1–P12 (M4)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6091
**Assigned-to**: unassigned

---

## Context

The three FilterBar codes that need the data model — `FILTER_SOURCE_AMBIGUOUS`, `FILTER_COLUMN_ABSENT`,
`FILTER_DATE_RANGE_SOURCE` — are raised at envelope level, where `dataModel` and `parrot_data_sources` are
visible. A wrong hard error here exhausts the producer's repair loop, so the checks raise **only what the
envelope proves** (spec §2 *Source resolution*, Decisions `filterbar-hard-codes-opted-in-only`). Source names are
resolved exactly as navigator-svelte FEAT-1078's `filter-sources.ts` does (Q2, decided by the maintainers 2026-12-04,
`sdd/state/FEAT-967/source-parity.md`): normalise the written `source` to a bare key, then lane → `data.<k>` →
`<k>.rows`. The tests carry the parity cases **P1–P12 by name** so TASK-6098 can check them against the merged
renderer (R2). The task also extends `_validate_filter_params` to `dateRange` parameters `{source, from, to}`.
Spec §3 Module 4, AC11.

---

## Scope

**Ladder**: M4 — R7 · reuses `_validate_filter_params` (`catalog/__init__.py:538`), `_pointer_get` (`_conformance.py:635`), `LinkedSources` (`linked/models.py:284`), `_DATA_SOURCES_KEY` (`__init__.py:519`) · est. ~150 LOC

- Add private helpers `_normalise_filter_source(written) -> str | None` and `_resolve_filter_source(key, lanes, data_model) -> tuple[str, Any] | None` implementing the spec §2 normalisation table and resolution order (`"lane"` → `parrot_data_sources[k]`; `"baked"` → `dataModel.data.<k>`; `"inline"` → `dataModel.<k>.rows`).
- Add `_validate_filter_sources(envelope, issues)` and call it from `validate_envelope` for a `CreateSurface`, right **before** `_validate_mermaid_sources(envelope, issues)` (`:1055`), only when `filterbar-v2` is enabled; check only opted-in FilterBars (`_is_opted_in`, TASK-6091).
- Extend `_validate_filter_params` (gate open only): `control: "dateRange"` with `param: {source, from, to}` (no `name`) — unknown source → `FILTER_PARAM_UNKNOWN_SOURCE`; derived source, or an endpoint undeclared in `source.params` or listed in `source.locked` → `FILTER_PARAM_UNDECLARED`; at most one issue per filter, `from` checked before `to`, message names the failing endpoint. Legacy `{source, name}` behaviour unchanged.
- Tests: `test_source_checks`, `test_inference_requires_evidence`, `test_source_resolution_parity` (P1–P12) in `test_conformance_filterbar.py`; `test_date_range_params` in `linked/test_validate_filterbar_params.py`.

**NOT in scope**: paged or widget-owned source capability (renderer-side, spec Non-Goals); filling `options` from data; `dataMeta` completeness (renderer-only); shape errors (TASK-6091's `FILTER_SHAPE_INVALID`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | resolver helpers, `_validate_filter_sources`, call site, `_validate_filter_params` date-range branch |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py` | MODIFY | source tests + P1–P12 parity cases |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py` | MODIFY | `test_date_range_params` |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`. `C=` `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`.

### Verified Imports
```python
# inside functions (as C/__init__.py:645-648 does — `_conformance` imports this module, so import lazily):
from parrot.outputs.a2ui.catalog._conformance import _is_opted_in               # created by TASK-6091
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix              # FILTERBAR_V2 from TASK-6088
from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources  # verified: C/__init__.py:648
from pydantic import ValidationError                                             # verified: C/__init__.py:645
from parrot.outputs.a2ui.catalog.base import FILTER_COLUMN_ABSENT, FILTER_DATE_RANGE_SOURCE, FILTER_SOURCE_AMBIGUOUS  # created by TASK-6091
# tests
from parrot.outputs.a2ui.catalog import DEFAULT_CATALOG_ID, ProducerOrigin, validate_envelope   # verified: linked/test_validate_filterbar_params.py:8
from parrot.outputs.a2ui.catalog.base import CatalogValidationError                            # verified: :9
from parrot.outputs.a2ui.models import Component, CreateSurface, Extensions, SurfaceMetadata   # verified: :10
```

### Existing Signatures to Use
```python
# C/__init__.py
_DATA_SOURCES_KEY = "parrot_data_sources"                                     # :519
FILTER_PARAM_UNKNOWN_SOURCE = "FILTER_PARAM_UNKNOWN_SOURCE"                   # :521
FILTER_PARAM_UNDECLARED = "FILTER_PARAM_UNDECLARED"                           # :523
def _validate_filter_params(envelope: CreateSurface, sources: dict[str, Any], issues: list[dict[str, Any]]) -> None:  # :538
            source_key, name = param.get("source"), param.get("name")         # :565 (legacy branch; `continue` at :567 when name not str)
            path = f"{comp.id}.filters[{index}].param"                         # :568
            if getattr(source, "kind", "query_slug") == "derived":             # :579
def _validate_linked_sources(envelope, *, origin, issues) -> None:            # :624; reads raw at :632; calls _validate_filter_params at :776
def validate_envelope(envelope, *, origin=ProducerOrigin.TOOL, ...) -> None:  # :779
    if isinstance(envelope, CreateSurface):                                   # :1052
        _validate_linked_sources(envelope, origin=origin, issues=issues)      # :1053
    _validate_mermaid_sources(envelope, issues)                               # :1055
# issues appended here are hard (validate_envelope raises CatalogValidationError when `issues` is non-empty, :1076-1082)

# C/_conformance.py
def _pointer_get(data: Any, pointer: str) -> tuple[bool, Any]:                # :635 (JSON-pointer walk, ~1/~0 unescape)

# packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py
class LinkedDataSource(BaseModel): kind: Literal["query_slug"]; params: dict[str, ParamSpec]; locked: list[str];
    transform: TransformSpec | None; target: str                              # :207-223
class TransformSpec: python: PythonTransform | None                           # :192-198
class DerivedDataSource(BaseModel): kind: Literal["derived"]; target: str      # :241-254
class LinkedSources(RootModel[dict[str, LinkedSource]])                        # :284 — key must equal target root token (:309-311)

# tests: linked/conftest.py:27 `linked_source` fixture (params firstdate/lastdate, target "/activity/rows");
#        tests/outputs/a2ui/conftest.py `filterbar_v2` / `filterbar_v2_disabled` (TASK-6088)
```

### Does NOT Exist
- ~~`_validate_filter_sources`, `_normalise_filter_source`, `_resolve_filter_source`~~ — created here.
- ~~A paged flag on `LinkedDataSource`~~ (`linked/models.py:207`) — paging is renderer-side.
- ~~`dataMeta` handling in ai-parrot~~ — the renderer's `complete` flag (parity P2/P6) is not computed here.
- ~~A "widget-owned" source kind in ai-parrot~~ — see P12 mapping below.
- ~~Any new code constant in `__init__.py`~~ — the three codes come from `base.py` (TASK-6091); `FILTER_PARAM_*` stay where they are.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#_validate_filter_params",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#validate_envelope",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#_validate_linked_sources",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_pointer_get",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py#LinkedSources",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py#DerivedDataSource"
  ]
}
```

---

## Implementation Notes

### Source resolution (spec §2, verbatim rules)
| Written `source` | Normalised key |
|---|---|
| `/data/<id>` (exactly two segments) | `<id>` |
| `/<key>/rows` (exactly two segments) | `<key>` |
| `<key>` (no leading `/`) | `<key>` |
| any other `/`-path | `None` (unresolvable) |

Bare `k` then resolves: `parrot_data_sources[k]` → `("lane", source)`; else `dataModel["data"][k]` is a list → `("baked", rows)`; else `dataModel[k]["rows"]` is a list → `("inline", rows)`; else `None`. A bare `k` is **not** the pointer `/k`.

### Findings — only what the envelope proves
- **Unresolvable / resolves to nothing**: no finding (baked rows may come later; the renderer degrades).
- **`FILTER_COLUMN_ABSENT`**: a *named* source resolving to `baked`/`inline` rows that are a **non-empty** list in which **no** row dict has the key (`optionsFrom.column`/`boundsFrom.column` when given, else the filter `column`). Lanes never prove absence.
- **`FILTER_SOURCE_AMBIGUOUS`** (inference: `optionsFrom`/`boundsFrom` without `source`): candidates are inspectable non-empty row lists at `dataModel.data.<id>`, `dataModel.<k>.rows` and top-level `dataModel.<k>` lists; exclude a pointer bound **only** by `Chart.data.path` (FEAT-1078: inference ignores chart row sets); count each pointer once and dedupe the same list object reached twice (aliases); a candidate *proves* the column when some row carries it. Raise only when **two or more** distinct proven candidates exist. Zero proven, empty lists, unknown lane columns, and one inline match plus unknown lanes → no finding.
- **`FILTER_DATE_RANGE_SOURCE`**: a `dateRange` whose source (named, `boundsFrom.source`) resolves to a lane that is a `DerivedDataSource` or has `transform.python`.
- `parrot_data_sources` that fails `LinkedSources` validation → skip the whole source check for the envelope (`DATA_SOURCE_INVALID` is already reported; without parsed lanes, lane precedence cannot be proven).
- Paths: `f"{comp.id}.filters[{index}]"` — same family as `_validate_filter_params`' `…param` paths.

### Parity cases P1–P12 (from `sdd/state/FEAT-967/source-parity.md`; same fixtures, ai-parrot expectations)
Fixture unless stated: `dataModel = {"data": {"visits": ROWS}}`, `ROWS` rows carry `region` (use the TASK-6093 golden's rows shape: `region`, `fiscal_month`, `gtw`, `status`, `termination_date`, …). Use `origin=ProducerOrigin.TOOL` (LLM envelopes may not carry `parrot_data_sources`).

| # | Input | ai-parrot expected (key, kind, finding) |
|---|---|---|
| P1 | `source: "/data/visits"`, column `region` | `visits`, `baked`, none |
| P2 | P1 + `dataMeta: {visits: {complete: true}}` | same as P1 (`complete` is renderer-only) |
| P3 | `source: "visits"` | same as P1 |
| P4 | `dataModel = {k: {rows: ROWS}}`, `source: "/k/rows"` | `k`, `inline`, none |
| P5 | P4 with `source: "k"` | same as P4 |
| P6 | P4 + `parrot_data_sources: {k: <query_slug lane, target "/k">}` | `k`, `lane` (lane precedence), none |
| P7 | inference, one set carries `region` | resolves `visits`, none |
| P8 | inference, `data: {a: ROWS, b: ROWS}` | `FILTER_SOURCE_AMBIGUOUS` |
| P9 | inference, `data: {a: ROWS, chart: ROWS}`, `/data/chart` bound only by a Chart | resolves `a`, none |
| P10 | `source: "/data/visits"`, column `ghost` | `FILTER_COLUMN_ABSENT` |
| P11 | `source: "/data/nope"` and `source: "/nope/x"` | unresolvable → **no hard finding** (svelte: `FILTER_COLUMN_ABSENT`) |
| P12 | `source: "w"`, `w` not offered for date ranges | `w` as a `derived` lane, and as a lane with `transform.python`: `dateRange` → `FILTER_DATE_RANGE_SOURCE`; a `select` on `w` → none |

**Two recorded divergences — do not "fix" them, write them in the Completion Note:**
- P11: `source-parity.md` says "soft finding (parrot)", but spec §2 defines no soft code and says an unresolvable source "is **not** an error here". Follow §2: assert no `FILTER_*` issue.
- P12: ai-parrot has no "widget-owned" kind; the spec §2 cases "not offered" for date ranges are the derived / `transform.python` lanes, so P12 uses those.

These Python tests are **provisional** for R2: TASK-6098 must record the same cases passing against the merged svelte renderer.

---

## Implementation Blueprint

### Steps (in order)
1. Add the two resolver helpers below `_validate_filter_params` — *why*: one place normalises names, shared by both checks.
2. Add `_validate_filter_sources` and its call site — *why*: data-model facts are envelope-level.
3. Add the date-range branch to `_validate_filter_params` — *why*: it is the existing linked-source call site (`:776`).
4. Write the tests (P1–P12 parametrised with `ids=["P1", …, "P12"]`); run the Validation Commands.

### `catalog/__init__.py` — helpers (MODIFY)
```python
# AFTER — insert below the end of `_validate_filter_params` (its body ends :602), above `def _validate_mermaid_sources(` (:605; occurrences: 1)
def _normalise_filter_source(written: Any) -> str | None:
    """Normalise a FilterBar ``source`` to a bare key (FEAT-1078 parity; spec §2 table).

    ``/data/<id>`` → ``<id>``; ``/<key>/rows`` → ``<key>``; a bare ``<key>`` → itself; anything else → ``None``.
    """
    if not isinstance(written, str) or not written:
        return None
    if not written.startswith("/"):
        return written
    parts = [p.replace("~1", "/").replace("~0", "~") for p in written[1:].split("/")]
    # FILL IN: len(parts) == 2 and parts[0] == "data" and parts[1] → parts[1];
    #   len(parts) == 2 and parts[1] == "rows" and parts[0] → parts[0]; else None
    return None


def _resolve_filter_source(key: str, lanes: Mapping[str, Any], data_model: Mapping[str, Any]) -> tuple[str, Any] | None:
    """Resolve a bare key in svelte's order: lane, ``dataModel.data.<k>``, ``dataModel.<k>.rows``."""
    if key in lanes:
        return "lane", lanes[key]
    # FILL IN: data_model.get("data") dict with list at key → ("baked", list);
    #   data_model.get(key) dict with list "rows" → ("inline", list); else None
    return None
```

### `catalog/__init__.py` — `_validate_filter_sources` (MODIFY)
```python
def _validate_filter_sources(envelope: CreateSurface, issues: list[dict[str, Any]]) -> None:
    """Append FILTER_SOURCE_AMBIGUOUS / FILTER_COLUMN_ABSENT / FILTER_DATE_RANGE_SOURCE for opted-in FilterBars.

    Raises only what the envelope proves (spec §2): an unresolvable source is not an error; unknown lane
    columns and incomplete inventories never produce a hard finding. Never raises.
    """
    from pydantic import ValidationError

    from parrot.outputs.a2ui.catalog._conformance import _is_opted_in
    from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources

    meta = envelope.metadata
    raw = meta.extensions.root.get(_DATA_SOURCES_KEY) if meta is not None and meta.extensions is not None else None
    try:
        lanes = LinkedSources.model_validate(raw).root if raw else {}
    except ValidationError:
        return  # DATA_SOURCE_INVALID is already reported; lane precedence cannot be proven
    data_model = envelope.data_model if isinstance(envelope.data_model, dict) else {}
    # FILL IN: chart_only = pointers bound by Chart `data.path` and by no other component (use _binding_paths, :526)
    # FILL IN: candidates = {pointer: rows} for non-empty lists at /data/<id>, /<k>/rows, /<k>; drop chart_only;
    #   dedupe identical list objects (id()) keeping one pointer
    for comp in envelope.components:
        if comp.component != "FilterBar":
            continue
        props = comp.model_extra or {}
        if not _is_opted_in(props):
            continue
        filters = props.get("filters") if isinstance(props.get("filters"), list) else []
        for index, flt in enumerate(filters):
            if not isinstance(flt, dict):
                continue
            # FILL IN: ref = flt.get("optionsFrom") or flt.get("boundsFrom") (dicts only); column = ref.get("column")
            #   or flt.get("column") (str only); named → normalise+resolve → ABSENT on non-empty baked/inline rows
            #   lacking the column; dateRange + lane Derived/transform.python → DATE_RANGE_SOURCE;
            #   inference → proven = [p for p, rows in candidates if any(isinstance(r, dict) and column in r for r in rows)];
            #   len(proven) >= 2 → AMBIGUOUS naming the pointers. Path f"{comp.id}.filters[{index}]".
```
```python
# occurrences: 1 (verified: grep -c '    _validate_mermaid_sources(envelope, issues)' C/__init__.py)
# BEFORE — insert above `    _validate_mermaid_sources(envelope, issues)` (verified: C/__init__.py:1055)
    from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix

    if isinstance(envelope, CreateSurface) and _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES:
        _validate_filter_sources(envelope, issues)
```

### `catalog/__init__.py` — date-range params (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            source_key, name = param.get("source"), param.get("name")' C/__init__.py)
# BEFORE — insert above that line (verified: C/__init__.py:565), inside the per-filter loop
            if flt.get("control") == "dateRange" and gate_open:
                # FILL IN: endpoints = (param.get("from"), param.get("to")); require str source and str endpoints
                #   (else continue — malformed is TASK-6091's FILTER_SHAPE_INVALID); unknown source →
                #   FILTER_PARAM_UNKNOWN_SOURCE; derived → FILTER_PARAM_UNDECLARED; then for label, endpoint in
                #   (("from", …), ("to", …)): locked or not in source.params → FILTER_PARAM_UNDECLARED naming `label`,
                #   then break (one issue per filter). Path f"{comp.id}.filters[{index}].param".
                continue
```
Compute `gate_open = _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES` once at the top of `_validate_filter_params` (lazy `_ix` import there too).

**Why**: the legacy branch is untouched, so gate-off and `{source, name}` behaviour stays byte-for-byte the
same (AC11, `test_validate_filterbar_params.py` existing cases).

### FILL IN checklist
- [ ] `_normalise_filter_source`, `_resolve_filter_source`; bounded by the spec §2 table and P1–P6/P11.
- [ ] candidate inventory, chart-only exclusion, alias dedupe; bounded by AC11 and P7–P9.
- [ ] per-filter findings; bounded by spec §2 codes table rows 9–11.
- [ ] date-range branch; bounded by spec §2 *Date-range parameter validation*.
- [ ] tests: P1–P12 by name + lane precedence, chart-only exclusion, aliases, empty rows, unknown lane columns.

---

## Acceptance Criteria

- [ ] AC11: source checks raise only what the envelope proves; unresolvable sources, zero matches and unknown lane columns never cause false absence/ambiguity; nested pointers and alias dedupe are tested; with the gate open date-range params validate their source and both endpoints with the existing `FILTER_PARAM_*` codes; legacy and gate-off behaviour preserved.
- [ ] `test_source_resolution_parity` carries P1–P12 by name, with the two divergences (P11, P12) asserted as written above and recorded in the Completion Note.
- [ ] Nothing here runs with the gate closed; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

```python
# append to packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog.base import CatalogValidationError
from parrot.outputs.a2ui.models import CreateSurface, Extensions, SurfaceMetadata

PARITY = [  # FILL IN: one entry per row P1..P12 of the table above: (id, envelope kwargs, expected key, kind, codes)
]


@pytest.mark.parametrize("case", PARITY, ids=[c[0] for c in PARITY])
def test_source_resolution_parity(filterbar_v2, case):
    """FEAT-967 Q2 parity cases (sdd/state/FEAT-967/source-parity.md). Provisional until TASK-6098 records them
    against the merged FEAT-1078 renderer (R2)."""
    ...


def test_source_checks(filterbar_v2): ...                 # FILL IN: spec §4 row (ABSENT, AMBIGUOUS, chart-only, DATE_RANGE_SOURCE, unresolvable)
def test_inference_requires_evidence(filterbar_v2): ...   # FILL IN: zero matches, empty rows, two unknown lanes, one inline + unknown lanes, nested pointers, aliases


# append to packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py
def test_date_range_params(linked_source, filterbar_v2): ...  # FILL IN: valid from/to pass; unknown/derived source, undeclared and locked from/to fail; malformed does not crash; gate off (filterbar_v2_disabled variant) and legacy unchanged
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec (§2 *Source resolution*) **and** `sdd/state/FEAT-967/source-parity.md`; check TASK-6091 is `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes. When a case is unclear, choose "no finding" — the spec's rule is to raise only what the envelope proves — and write the case in the Completion Note.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-6092 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note (including the P11/P12 divergences), commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: Source normalisation/resolution, _validate_filter_sources (provable facts only), dateRange param validation; P1-P12 parity tests. Recorded divergences: P11 — source-parity.md says soft finding (parrot) but spec §2 defines no soft code and says an unresolvable source is not an error, so no FILTER_* issue is raised. P12 — ai-parrot has no widget-owned kind; derived and transform.python lanes are the 'not offered for date ranges' sources. Python parity tests are provisional for R2 (TASK-6098). 85 passed.

**Deviations from spec**: none
