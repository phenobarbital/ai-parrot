# TASK-6176: M1 validator half: offered_reaction_args and back.widget dropped while drill is closed

**Feature**: FEAT-983 — A2UI catalog — drill, tabs and selection phases
**Spec**: `sdd/specs/a2ui-catalog-drill-navigation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §1 gap 1, §2 D4, D6, §3 Module 1, Q5 (ship now). `back` ships with `overlays`, its args always carry `widget`, and the renderer degrades `back {widget}`. This task closes the gap on the validator side and adds the phase-aware args helper; the export half (artifact loses `widget`) is TASK-6180, version-sequenced.

---

## Scope

- Add `offered_reaction_args(name) -> dict` to `_interactions.py`: a deep copy of `_ARGS[name]` limited to the enabled phase — `back` loses `widget` while `drill` is closed; `clear.scope.enum` is `filters|all` plus `selection` (with `selection`) and `drill` (with `drill`). `reaction_args_schema` stays the full contract.
- `_conformance.py`: at LLM call sites, a `back` action carrying `widget` while `drill` is closed → soft `UNKNOWN_PROP` and the key is dropped from the cleaned component; `_check_action` ignores that key (no hard finding, no target check).
- Tests in `test_interactions.py` and `test_conformance_interactions.py`.

**NOT in scope**: `export.py` and the always-on `back` guide line (TASK-6180, blocked); `DRILL_SCHEMA` and drill target rules (TASK-6177).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | add offered_reaction_args |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | soft-drop back.widget while drill is closed |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | MODIFY | offered_reaction_args tests |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py` | MODIFY | back_widget_stripped/kept tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the `dev` clone at `712a2ba002`, 2026-12-06. Use these exact names; grep anything not listed.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix        # _conformance.py (used as _ix.ENABLED_FEATURES)
from parrot.outputs.a2ui.catalog.parrot._interactions import offered_schema, reaction_args_schema, shipped_reactions  # _conformance.py:63-65
from parrot.outputs.a2ui.catalog.base import UNKNOWN_PROP                 # base.py:112 (already imported by _conformance)
```

### Existing Signatures to Use
```python
# parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})  # :39
_ARGS: Final[dict[str, dict[str, Any]]]   # clear :207-218 (scope enum :215), back :271-278 (widget :277)
def reaction_args_schema(name: str) -> dict[str, Any]:   # :294 (occ 1) — deep copy of _ARGS[name]

# _conformance.py
_SOFT_CODES: Final[frozenset[str]] = frozenset({UNKNOWN_PROP, INVALID_PROP_VALUE, UNKNOWN_EXTENSION})  # :100
def _finding(code, message, comp, prop, action, path=None) -> _Finding   # :201
def _analyze(component, *, origin, surface_catalog_id, check_origin_rules=True) -> tuple[dict, list[_Finding]]  # :525
    if resolved == DEFAULT_CATALOG_ID and name in STRIP_COMPONENTS:   # :547 (occ 1)
def _check_action(action, *, comp, event, by_id, origin, incoming, complete) -> list[dict]   # :653
    jsonschema.Draft202012Validator(reaction_args_schema(call)).iter_errors(args)   # :729
    return _check_targets(call, args, by_id, complete=complete, owner=owner)        # :737 (occ 1)
# interactions are validated from the RAW dicts (dicts[comp.id], :1140-1172), the cleaned copy comes from _analyze
```

### Does NOT Exist
- ~~`offered_reaction_args`~~ — does not exist yet (you add it).
- ~~a phase filter on function args in `export.py`~~ — export emits the static `args_schema` (:324); changing that is TASK-6180.
- ~~`back` emitted on Map/Chart `blankClick` without `overlays`~~ — irrelevant here; `back` is allowed on `blankClick` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#reaction_args_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_action",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_analyze"
  ]
}
```

---

## Implementation Notes

- Lazy gate: read `ENABLED_FEATURES` at call time, never at import (D16).
- **Artifact invariant (tonight's version policy):** with the production gate (`ENABLED_FEATURES` unchanged) the exported catalog must stay byte-identical, so `test_export_artifact.py::test_committed_artifact_is_fresh` stays green without regenerating the artifact or bumping the version. If your change alters the export, stop and report.
- The strip must run where cleaned components are produced (`_analyze`), for every Parrot component that carries `interactions` (Chart, Map), not only `STRIP_COMPONENTS`; the hard pass (`_check_action`) must then ignore `back.widget` while `drill` is closed so the raw dict does not produce a hard finding or a target check.
- Update `strip_unknown_props`' docstring line "`interactions` … never touched" to name this one exception.
- Parallel features tonight (ai-parrot FEAT-980 page-finish-catalog, FEAT-981 photo-gallery, FEAT-982 map-regions, FEAT-984 micro-charts) also edit `_interactions.py`, `_conformance.py`, `chart.py`, `guide.py`/`guide_examples.py` and share the GUIDE_MAX_CHARS budget; keep the change minimal and localized — merge conflicts are resolved tomorrow.

---

## Implementation Blueprint

### Steps (in order)
1. Add `offered_reaction_args` — *why*: one phase-aware source for TASK-6180's export and this validator.
2. Soft-drop `back.widget` in `_analyze` while drill is closed — *why*: D4 (LLM call sites strip).
3. Make `_check_action` ignore that key under the same condition — *why*: no hard finding from the raw dict.
4. Tests: closed → finding + dropped; drill flag flipped in the test → kept, no finding.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def reaction_args_schema(name: str) -> dict\[str, Any\]:' parrot/_interactions.py)
# AFTER — insert below reaction_args_schema (verified: parrot/_interactions.py:294-300)
def offered_reaction_args(name: str) -> dict[str, Any]:
    """Args schema of reaction ``name`` limited to the enabled phase (FEAT-983 D4, D6).

    ``back`` loses ``widget`` while ``drill`` is closed; ``clear.scope`` offers ``selection`` and ``drill``
    only with their features. Read lazily from ``ENABLED_FEATURES``; never mutates ``_ARGS``.

    Raises:
        KeyError: If ``name`` is not one of :data:`DEFINED_REACTIONS`.
    """
    schema = copy.deepcopy(_ARGS[name])
    props = schema.get("properties", {})
    if name == "back" and "drill" not in ENABLED_FEATURES:
        props.pop("widget", None)
    if name == "clear":
        # FILL IN: props["scope"]["enum"] = ["filters", "all"] + phase values in the order selection, drill — bounded by D6
        pass
    return schema
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    if resolved == DEFAULT_CATALOG_ID and name in STRIP_COMPONENTS:' _conformance.py)
# BEFORE that line (verified: _conformance.py:547) insert:
    if resolved == DEFAULT_CATALOG_ID and "drill" not in _ix.ENABLED_FEATURES:
        _strip_back_widget(comp, findings)

# new module-level helper (place it next to _check_props):
def _strip_back_widget(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-983 D4: drop ``back.widget`` (soft UNKNOWN_PROP) while ``drill`` is closed."""
    interactions = comp.get("interactions")
    if not isinstance(interactions, dict):
        return
    # FILL IN: for each event -> action (single or list) whose functionCall.call == "back" and args has "widget":
    # pop it and append _finding(UNKNOWN_PROP, "...back.widget needs the drill feature; dropped...", comp,
    # f"interactions.{event}.widget", "dropped") — bounded by D4 (soft, key dropped, chart still valid)

# occurrences: 1 (verified: grep -c '    return _check_targets(call, args, by_id, complete=complete, owner=owner)' _conformance.py)
# FILL IN: in _check_action, before the jsonschema validation (:729), when call == "back" and "drill" not in
# _ix.ENABLED_FEATURES, validate/target-check `{k: v for k, v in args.items() if k != "widget"}` — bounded by D4
```

### FILL IN checklist
- [ ] `clear.scope` enum by phase — D6
- [ ] `_strip_back_widget` walk — D4
- [ ] `_check_action` exception — D4
- [ ] docstring note in strip_unknown_props

---

## Acceptance Criteria

- [ ] `offered_reaction_args('back')` has no `widget` with the production gate and has it with `drill` enabled in the test.
- [ ] `offered_reaction_args('clear')` scope enum is `filters|all` today; gains `selection`/`drill` only with those flags.
- [ ] `back {widget}` with drill closed → one soft `UNKNOWN_PROP`, key dropped, no hard finding; with drill flipped → no finding.
- [ ] Committed artifact unchanged (`test_export_artifact.py` green); every new assertion mutation-checked.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py (extend)
def test_back_widget_stripped_when_drill_closed():
    """Soft finding, key dropped, chart otherwise valid."""
    # FILL IN: Chart with blankClick: back{widget:'c'}; strip_unknown_props(..., origin=LLM) -> UNKNOWN_PROP soft,
    # cleaned interactions have no widget; validate_envelope(..., props_mode='raise') raises nothing hard for it

def test_back_widget_kept_when_drill_open(monkeypatch):
    # FILL IN: monkeypatch ix.ENABLED_FEATURES |= {'drill'} (and the drill prop via enable_all_features if needed); no finding
```

---

## Agent Instructions

1. Work in the FEAT-983 worktree (`parrot sdd worktree ensure --slug a2ui-catalog-drill-navigation --feature-id FEAT-983`), never on `dev`.
2. Check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-drill-navigation.json`; mark this task `in-progress`.
3. Re-verify the Codebase Contract (grep each anchor; a count of 0 is drift: stop and report).
4. Start from the Implementation Blueprint, complete every `FILL IN`, never change a fixed signature or path.
5. Run the Validation Commands; mutation-check every new assertion (revert the line, see red, restore by
   re-applying the edit, never `git checkout`).
6. Commit only the files listed above; close with `parrot sdd task close TASK-6176 a2ui-catalog-drill-navigation verified`; fill in the
   Completion Note.
7. Activate the project venv first; run only the listed test files (never a full-suite pytest). `ruff check` the touched files.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback, no coder MCP)
**Date**: 2026-12-06
**Notes**: Added `offered_reaction_args` (back loses `widget` while drill closed; `clear.scope` gains selection/drill by phase), `_strip_back_widget` in `_analyze` (soft UNKNOWN_PROP, key dropped, all origins) and `_check_action` ignores `widget` while drill closed. Strip mutation-checked (reverting the call turns the new tests red). Committed artifact unchanged; test_export_artifact green. Pre-existing ruff B007 at `_conformance.py:1097` left untouched.

**Deviations from spec**: none
