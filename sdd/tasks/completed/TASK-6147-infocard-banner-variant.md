# TASK-6147: `InfoCard.variant: "banner"` (M5)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6146
**Assigned-to**: unassigned

Paths: `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`, `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## Context

Spec D6 and M5. troc-0 opens its second section with a full-width navy strip "Actuals as of October 2026". Ungated: an
old renderer falls back to the default card, which is legible.

## Scope

- `INFOCARD_SCHEMA.variant` enum becomes `["default", "hero", "banner"]`; the description names banner:
  "a full-width section title strip; any number per page; `asOf`/`asOfLabel` apply".
- INFOCARD INSTRUCTIONS: one sentence for banner (a section divider, unlike hero which is once per page, first).
- Fixture-only example `section_banner` (`requires: frozenset()`, `"guide": False`): a Column with an InfoCard
  `variant: "banner"`, `title: "Actuals as of October 2026"`, then a KPICard.
- `export --write`; tests in a new `T/catalog/test_infocard_banner.py`: enum in the artifact; `banner` kept, an unknown
  variant dropped with `INVALID_PROP_VALUE`; `lower()` of a banner InfoCard still produces a Basic tree (no crash).

**NOT in scope**: a nested chart inside the banner (needs `Card` composition, spec D6); renderer styling.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` | MODIFY | enum + instructions |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | `section_banner` fixture |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | `export --write` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | `export --write` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py` | CREATE | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_SCHEMA   # verified: CAT/parrot/infocard.py:19
```

### Existing Signatures to Use
```python
# CAT/parrot/infocard.py:28-32
#        "variant": {"type": "string", "enum": ["default", "hero"],          (line 30, occurrences: 1)
#            "description": "`hero` = page header block rendered without a card frame; use one per page, first."},
# CAT/parrot/infocard.py:42-49 asOf / asOfLabel already exist (reuse, do not add)
# CAT/parrot/infocard.py:52-57 INFOCARD_INSTRUCTIONS; line 56: "stamp or a binding) and `asOfLabel` (default 'Data as of', <= 32 chars). Display-only."
# CAT/parrot/infocard.py:60 @register_component("InfoCard") ... def lower(self, component, data_model) -> BasicTree
```

### Does NOT Exist
- ~~a `Banner`/`Section` component~~ — spec D6: a variant, not a component.
- ~~`InfoCard.chart`/`children`~~ — out of scope.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)
1. Widen the enum and its description — *why*: a variant keeps the vocabulary small (D6).
2. Add the instruction sentence before " Display-only." — *why*: the agent must know banner may repeat, hero may not.
3. Fixture, `export --write`, tests (mutation: remove `"banner"` from the enum → the keep test goes red).

### `CAT/parrot/infocard.py` (MODIFY)
```python
# REPLACE line 30 (occurrences: 1):
            "enum": ["default", "hero", "banner"],
# FILL IN: extend the description at line 31 with the banner meaning — bounded by one sentence.
# FILL IN: INSTRUCTIONS line 56 — insert "`variant`='banner' is a full-width section title strip (any number per
#          page, e.g. 'Actuals as of October 2026'). " before "Display-only."
```

## Acceptance Criteria
- [ ] `banner` offered and kept; unknown variants still dropped; existing fixtures valid; `export --check` clean.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

## Agent Instructions
Never hand-edit the artifact or lock. Close with `parrot sdd task close TASK-6147 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Anchors matched. Artifact+lock regenerated by export --write. 130 passed, 3 xfailed (banner/guide/export/system_a_props/conformance_props/parity). Mutation (drop 'banner' from enum) turned the banner tests and artifact freshness red; restored. The fixture needed a non-empty dataModel (test_examples_are_full_create_surface_documents), so the KPI value is bound to /revenue.
