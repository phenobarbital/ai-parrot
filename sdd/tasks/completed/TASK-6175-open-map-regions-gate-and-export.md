# TASK-6175: Open the `map-regions` gate — catalog minor, export, re-vendor (M5 + M6) — BLOCKED-EXTERNAL

**Feature**: FEAT-982 — A2UI catalog: Map region choropleth (`regions`, `regionField`, `valueField`, `colorScale`)
**Spec**: `sdd/specs/a2ui-map-regions-catalog.spec.md`
**Status**: blocked-external — catalog version sequencing, decided by the maintainers after the parallel build; and navigator-svelte
FEAT-1091 must be merged to navigator-svelte `dev` first (spec D8, AC6)
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6172, TASK-6173, TASK-6174
**Assigned-to**: unassigned

---

## Context

Spec D7 + D8 (rev 0.2). With `map-regions` closed, `export.py:310` strips the region props, so the artifact did not change
in TASK-6171..6174. Opening the gate is what changes the artifact, so this one task carries everything version-related:
open the gate, write the `MapLayer` docstring entries (the docstring is exported as `$defs.MapLayer.description`), bump
the catalog minor, regenerate the artifact and lock, and re-vendor to navigator-svelte and report-builder.

**Do not start this task** until the maintainers has decided the catalog version sequence for tonight's parallel A2UI features and
navigator-svelte FEAT-1091 is merged. The version number is chosen at that time (it is `1.7.0` at approval; other
features may have taken the next minors).

---

## Scope

- Add `"map-regions"` to `ENABLED_FEATURES` (`_interactions.py:39`) and update the comment above it.
- Add the four `MapLayer` docstring Attributes entries (`regions`, `region_field`, `value_field`, `color_scale`).
- Bump `PARROT_CATALOG_VERSION` (`catalog/base.py:56`) to the minor the maintainers assigns.
- Regenerate `catalog/parrot/spec/parrot_catalog.json` + `version.lock` with the export script; pass
  `scripts/a2ui/check_catalog_version.py`.
- Gate tests: flip the closed-by-default assertions in `test_map_regions_model_gate.py` to "open by default" (keep the
  closed-state tests by monkeypatching the gate off); `test_filterbar_gate.py`: add the region props to the `"Map"`
  `REVIEWED_MIGRATIONS` entry (`:65-68`, `"defs": ("MapLayer",)`) and the D6 sentence to its `instructions_inserts` if
  the baseline comparison requires it; `test_export_artifact.py`: assert the artifact contains `"regionField"`.
- Decide with the maintainers whether `map_regions_choropleth` is printed in the guide; if yes it must fit `GUIDE_MAX_CHARS` by
  trimming wording — never raise the constant.
- Update the wiki subsection's gate status from "closed" to "open (catalog <version>)".
- Re-vendor with `scripts/a2ui/revendor.py` to navigator-svelte (`src/lib/components/agents/canvas/a2ui/schema/`) and
  report-builder, as separate PRs in those repos.

**NOT in scope**: any new rule or prop.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | open the gate |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | MapLayer docstring entries |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | catalog minor |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py` | MODIFY | gate open by default |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py` | MODIFY | Map migration entry |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | artifact has regionField |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | gate status |

---

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` `13ddb15746` — re-verify everything when the block lifts; other features will have moved these
files and the version.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import export  # export.render_artifact() -> (artifact, lock), export.py:372
```

### Existing Signatures to Use
```python
# _interactions.py:39
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})
# base.py:56
PARROT_CATALOG_VERSION: Final[str] = "1.7.0"
# test_filterbar_gate.py:65-68 — "Map": {"properties": (), "defs": ("MapLayer",), "instructions_inserts": (...)}
# scripts/a2ui/check_catalog_version.py — a changed hash needs a strictly greater version; no bypass flag
# scripts/a2ui/revendor.py — re-vendor helper
```

### Does NOT Exist
- ~~A bypass flag on `check_catalog_version.py`~~.
- ~~Raising `GUIDE_MAX_CHARS`~~ — forbidden.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"},
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#MapLayer"
  ]
}
```

---

## Implementation Notes

- **Blocked-external**: catalog version sequencing — decided by the maintainers after the parallel build. Every parallel A2UI
  feature that changes the artifact has its own gate-open/export task; they are serialized by the maintainers.
- **Exclusive (`parallel: false`)**: regenerates a shared generated artifact (`spec/parrot_catalog.json`) and drives
  cross-repo re-vendors.
- Precedent: the `overlays` opening, commit `a0ff08864a` ("open the overlays gate — catalog 1.6.0").

---

## Implementation Blueprint

### Steps (in order)
1. Confirm the block is lifted (the maintainers' version decision; navigator-svelte FEAT-1091 merged).
2. Open the gate; add the docstring entries — *why*: D8; the docstring is exported.
3. Bump the minor; regenerate the artifact and lock — *why*: D7; the hash changes.
4. Update the gate tests and `test_filterbar_gate.py`'s Map entry.
5. Run the Validation Commands and `check_catalog_version.py`.
6. Re-vendor PRs in navigator-svelte and report-builder.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^ENABLED_FEATURES: frozenset' _interactions.py)
# REPLACE (verified: _interactions.py:39)
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})
# WITH — FILL IN: the set as it is on dev when the block lifts, plus "map-regions"
```

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            color.$' outputs.py inside MapLayer docstring — FILL IN: disambiguate
#   by quoting the `marker_color:` Attributes entry (models/outputs.py:791-795))
# AFTER the marker_color Attributes entry, add:
        regions: Renderer-provided region geometry ('us-states' | 'ca-provinces'); rows join by ``region_field``.
        region_field: Column with the region code or name.
        value_field: Numeric column filling each region on a sequential scale.
        color_scale: Sequential palette for ``value_field`` ('blues' | 'heat'); renderer default 'blues'.
```

### FILL IN checklist
- [ ] the version the maintainers assigns
- [ ] the gate set as on dev at that time
- [ ] guide printing decision (only by trimming)

---

## Acceptance Criteria

- [ ] AC5 — the catalog minor is bumped; artifact and lock regenerated; `check_catalog_version.py` passes.
- [ ] AC6 — `map-regions` is in `ENABLED_FEATURES` only after navigator-svelte FEAT-1091 merged.
- [ ] The artifact contains `"regionField"`; all gate tests green; `GUIDE_MAX_CHARS` unchanged.
- [ ] Re-vendor PRs opened in navigator-svelte and report-builder.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

Existing gate/export tests, flipped to the open state as described in Scope.

---

## Agent Instructions

1. Do not start while the index says `blocked-external`.
2. Worktree: `parrot sdd worktree ensure --slug a2ui-map-regions-catalog --feature-id FEAT-982`.
3. Re-verify every anchor; implement; run the Validation Commands and `python scripts/a2ui/check_catalog_version.py`.
4. Commit only the listed files; `parrot sdd task close TASK-6175 a2ui-map-regions-catalog verified`.

---

## Completion Note

**Completed by**: Claude (a2ui-catalog 1.8.0 release)
**Date**: 2026-12-06
**Notes**: Opened the `map-regions` gate in `ENABLED_FEATURES` as part of the single parrot-catalog 1.8.0 release (one export, all gates open). Waiver: the first-shot measurement prerequisite (attempt-1 rate >= 70 %) is WAIVED by the maintainers, 2026-12-06 (it was designed for a Gemini Flash agent that is no longer the target).

**Deviations from spec**: none
