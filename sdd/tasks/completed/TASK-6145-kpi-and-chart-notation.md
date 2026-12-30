# TASK-6145: KPI and Chart notation — `notation`, `signDisplay`, Chart `valueFormat` (M3)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6144
**Assigned-to**: unassigned

Paths: `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`, `T` = `packages/ai-parrot/tests/outputs/a2ui`,
`MODELS` = `packages/ai-parrot/src/parrot/models/outputs.py`.

---

## Context

Spec D4 and M3. the legacy-report author writes KPIs and chart labels compactly (`$5.46M`, `($193.9K)`, `+$110.6K`) and ledger cells in
full. Ungated: an old renderer ignores the props and prints full notation, which is correct, just longer.

**Compact rule (fixed, documented, not configurable)**: |v| ≥ 1,000,000 → 2 decimals + `M`; |v| ≥ 1,000 → 1 decimal +
`K`; below that, whole. Percent is never compacted. `signDisplay: "always"` prints `+` on positives (`+$110.6K`).
Accounting parentheses are the System A look's business (navigator-svelte FEAT-1082), never catalog vocabulary.

## Scope

- `KPICARD_SCHEMA` (hand-written) gains `notation` (`enum ["full","compact"]`) and `signDisplay`
  (`enum ["auto","always"]`), both optional with descriptions that state the default and the compact rule.
- `StructuredChartConfig` (`MODELS`) gains three optional fields, which `derive_schema` exports to `CHART_SCHEMA`:
  `value_format` (alias `valueFormat`, `Literal["number","currency","percent"]`), `notation` (`Literal["full","compact"]`),
  `sign_display` (alias `signDisplay`, `Literal["auto","always"]`). Place them after `limit` (`MODELS:543`).
- KPICard and Chart INSTRUCTIONS: one sentence each naming the props and the rule (ungated).
- `test_guide.py::test_prose_names_each_prop_per_component` gains `notation`, `signDisplay` (KPICard) and
  `valueFormat`, `notation`, `signDisplay` (Chart).
- Fixture-only example `compact_notation` (`requires: frozenset()`, `"guide": False`): a Column with a compact KPICard
  (`5458085`, currency), a signed one (`110619`, `signDisplay: always`) and a line Chart with `valueFormat: currency`,
  `notation: compact`.
- `export --write`.
- Tests in a new `T/catalog/test_notation_props.py`: schema enums in the exported artifact; an invalid value is dropped
  with `INVALID_PROP_VALUE` (the generic enum check at `CAT/_conformance.py` `_check_props` already does this — assert
  it, do not re-implement it); StructuredChartConfig accepts the aliases and defaults to `None`.

**NOT in scope**: the renderer formatting itself; DataTable notation; a threshold prop (the maintainers: no threshold).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | two props + instructions |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | three Chart fields |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | instructions |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | `compact_notation` fixture |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | `export --write` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | `export --write` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | prose list |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_notation_props.py` | CREATE | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.models.outputs import StructuredChartConfig          # verified: CAT/parrot/chart.py:20
from pydantic import BaseModel, Field                             # verified: MODELS:5 (Literal/Optional from typing, MODELS:1)
```

### Existing Signatures to Use
```python
# CAT/parrot/kpicard.py:48-56   "format": {"type": "string", "enum": ["percent", "currency", "number"], ...}
# CAT/parrot/kpicard.py:147     "interactions": interactions_schema("KPICard", enabled_only=False),   (occurrences: 1)
# CAT/parrot/kpicard.py:158     "and `format` (percent/currency/number — "                          (occurrences: 1)
# MODELS:364  class StructuredChartConfig(BaseModel)   model_config populate_by_name (MODELS:397)
# MODELS:543  limit: Optional[int] = Field(default=None, ge=1, description="Top-N for the `ranked` variant.")  (occurrences: 1)
# CAT/parrot/chart.py:27-31  CHART_SCHEMA = derive_schema(StructuredChartConfig, binding_fields=("data",), required=("type","x","y"))
# CAT/parrot/chart.py:58     "(first bar in the accent colour), `thresholds` ({goodAt, warnAt, direction}), `variant` "  (occurrences: 1)
# T/catalog/test_guide.py:117-125  test_prose_names_each_prop_per_component
# packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py:24  every StructuredChartConfig alias must be a CHART_SCHEMA prop
```

### Does NOT Exist
- ~~`notation`/`signDisplay` on KPICard or Chart~~, ~~Chart `valueFormat`~~ — created here.
- ~~`compactThreshold`~~, ~~`format: "compact"`~~ — rejected by the maintainers (no threshold) and spec D4 (no new format values).
- ~~`accounting`~~ prop — accounting parentheses are a renderer look decision (FEAT-1082).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_notation_props.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Add the KPICard props before `interactions` — *why*: hand-written schema, no derivation.
2. Add the Chart fields to the model — *why*: Chart props are derived; adding them to `CHART_SCHEMA` by hand would break
   `test_catalog_parity` and schema-by-construction (FEAT-473).
3. Instructions, prose test, fixture, `export --write`, tests.

### `CAT/parrot/kpicard.py` (MODIFY)
```python
# BEFORE line 147 `        "interactions": interactions_schema("KPICard", enabled_only=False),` (occurrences: 1)
        "notation": {
            "type": "string",
            "enum": ["full", "compact"],
            "description": "Default full. compact: >= 1M -> 2 decimals + M ($5.46M), >= 1K -> 1 decimal + K ($193.9K); percent never compacted.",
        },
        "signDisplay": {
            "type": "string",
            "enum": ["auto", "always"],
            "description": "Default auto. always: positives carry '+' (+$110.6K), for variances.",
        },
# and extend the INSTRUCTIONS sentence at line 158:
#   FILL IN: add ", `notation` (full|compact: $5.46M / $193.9K) and `signDisplay` (auto|always: +$110.6K for variances)"
#   right after the `format` clause — bounded by: one sentence, no gate markers.
```

### `MODELS` (MODIFY)
```python
# AFTER line 543 `    limit: Optional[int] = Field(default=None, ge=1, description="Top-N for the `ranked` variant.")` (occurrences: 1)
    value_format: Optional[Literal["number", "currency", "percent"]] = Field(
        default=None,
        alias="valueFormat",
        description="Meaning of the y values for axis, tooltip and labels; percent values are ratios (0.05 = 5%).",
    )
    notation: Optional[Literal["full", "compact"]] = Field(
        default=None,
        description="Default full. compact: >= 1M -> 2 decimals + M, >= 1K -> 1 decimal + K; percent never compacted.",
    )
    sign_display: Optional[Literal["auto", "always"]] = Field(
        default=None,
        alias="signDisplay",
        description="Default auto. always: positive values carry '+', for variance charts.",
    )
```

### `CAT/parrot/chart.py` (MODIFY)
```python
# AFTER line 58's sentence about variant/limit (occurrences: 1): add one ungated sentence:
#   "Number display: `valueFormat` (number/currency/percent), `notation` (full|compact: $5.46M, $193.9K) and "
#   "`signDisplay` (auto|always: +$30.8K). "
# FILL IN: place it before the ⟦cross-filter|…⟧ segment so it is printed in every phase.
```

### FILL IN checklist
- [ ] `compact_notation` fixture in `EXAMPLES` with `"guide": False`.
- [ ] Tests: enums in the artifact; invalid value dropped (`INVALID_PROP_VALUE`); parity holds; mutation: remove one enum
      value → its test goes red.

## Acceptance Criteria
- [ ] KPICard and Chart offer `notation`/`signDisplay`; Chart offers `valueFormat`; defaults unchanged (absent).
- [ ] Every existing fixture valid; `export --check` clean; guide unchanged in every phase.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_notation_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

## Agent Instructions
Never hand-edit the artifact or lock. Close with `parrot sdd task close TASK-6145 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Anchors matched. Artifact+lock regenerated by export --write. Notes: (1) derive_schema wraps Optional Literal fields in anyOf[enum,null], so the Chart enum test unwraps it; (2) test_phase1_has_no_deferred_examples in test_guide.py was widened to honour `guide: False` (the new ungated fixture is not printed); (3) the guide does not include component INSTRUCTIONS, so its length is unchanged. 135 passed, 3 xfailed across notation/guide/export/conformance_props/ratio/parity. Mutation (KPICard notation enum drop 'compact') turned 4 tests red; restored.
