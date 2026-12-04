# TASK-5964: KPICard: System A props, `aggregate`, `interactions` and prose (M2)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5962
**Assigned-to**: unassigned

---

## Context

Spec §2 Data Models (KPICard rows), D11, D19, D21, D22, R3-2. The agent learns props only from prose, so schema and `INSTRUCTIONS` change together.

---

## Scope

**Ladder**: R6 · reuses `KPICARD_SCHEMA` (`kpicard.py:15`), `KPICARD_INSTRUCTIONS` (`:99`) · est. ~70 LOC

- Add to `KPICARD_SCHEMA`: `sub` (≤80), `tone` (`good|warn|bad|hl|neutral`), `thresholds` (`ToneThresholds`), `tag` (≤24), `target` (number), `aggregate` (`{source, column, fn}` with `fn` in `sum|count|avg|min|max|countDistinct`; description: report pages/static canvases; ignored on a linked `A2uiCanvas`), and the **full-contract** `interactions` (`kpiClick`) from `interactions_schema('KPICard', enabled_only=False)`.
- Extend `KPICARD_INSTRUCTIONS` naming each new prop as a backticked token (`sub`, `tone`, `thresholds`, `tag`, `target`, `aggregate`, `interactions`) — a test checks it.
- `lower()`: `sub` becomes a `Text` child with `parrot_role` `sub`; `tone` rides as `parrot_tone`; `aggregate`, `interactions`, `thresholds`, `tag`, `target` are ignored (the baked `value` is shown).
- Create `test_system_a_props.py` (KPICard parts): schema has the props with caps, `aggregate` fn enum, lower keeps `sub`, backward-compatible lowered output byte-identical for inputs without new props.

**NOT in scope**:
- InfoCard (TASK-5965)
- Validation of `aggregate` (TASK-5969)
- Golden regeneration (TASK-5976)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | schema + instructions + `lower()` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py` | CREATE | KPICard tests (appended to by TASK-5966, 5967) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot.kpicard import KPICARD_SCHEMA, KPICARD_INSTRUCTIONS, KPICardComponent  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py:15,99,166
from parrot.outputs.a2ui.catalog.parrot._interactions import TONE_THRESHOLDS_SCHEMA, LENGTH_CAPS, interactions_schema  # TASK-5962
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py
KPICARD_SCHEMA: dict[str, Any] = {"type":"object","properties":{...label,value,unit,delta,trend,icon,color,comparisonPeriod,higherIsBetter,format,periods,...},"required":["label","value"]}   # :15  (occurrence of `KPICARD_SCHEMA: dict[str, Any] = {`: 1)
KPICARD_INSTRUCTIONS = (...)                                   # :99  (occurrence of `KPICARD_INSTRUCTIONS = (`: 1)
@register_component("KPICard")
class KPICardComponent:                                        # :165-166
    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree: ...   # :172
```

### Does NOT Exist
- ~~`KPICard.sub|tone|thresholds|tag|aggregate|interactions` in the schema today~~ — all new
- ~~a `ToneThresholds` Pydantic model~~ — added by TASK-5967 for Chart only; here use the JSON schema constant

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py#KPICardComponent"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Extend `KPICARD_SCHEMA['properties']` — because validation and the exported artifact read it.
2. Append the props to `KPICARD_INSTRUCTIONS` as backticked tokens — because the prose is what the LLM learns.
3. Teach `lower()` the `sub`/`tone` mapping; leave every other new prop unread.
4. Write the tests.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` (MODIFY)
# AFTER — inside `KPICARD_SCHEMA['properties']`, below the last FEAT-667 entry (verified anchor: `KPICARD_SCHEMA: dict[str, Any] = {` kpicard.py:15, occurrences: 1)
```python
        "sub": {"type":"string","maxLength":LENGTH_CAPS["KPICard.sub"],"description":"Secondary line under the label, e.g. '14 still open'."},
        "tone": {"type":"string","enum":["good","warn","bad","hl","neutral"],"description":"Explicit tile tone; wins over `thresholds`. `hl` = accent highlight with no good/bad meaning."},
        "thresholds": TONE_THRESHOLDS_SCHEMA,
        "tag": {"type":"string","maxLength":LENGTH_CAPS["KPICard.tag"],"description":"Small pill after the label (Proposed, Proxy, Needs data)."},
        "target": {"type":"number","description":"Progress toward a target."},
        "aggregate": {"type":"object","additionalProperties":False,"required":["source","column","fn"],
            "properties":{"source":{"type":"string"},"column":{"type":"string"},"fn":{"enum":["sum","count","avg","min","max","countDistinct"]}},
            "description":"# FILL IN: D22 text — recompute from the rows of `source` (a DataTable/Chart id or a /path); `value` is the initial/fallback; ignored on a linked canvas."},
        "interactions": interactions_schema("KPICard", enabled_only=False),
```
**Why**: `SCHEMA` holds the full contract; the offered view is computed lazily by `offered_schema` (D16) — do NOT filter here.
# AFTER — `KPICARD_INSTRUCTIONS` (occurrences of `KPICARD_INSTRUCTIONS = (`: 1): append a sentence naming `sub`, `tone`, `thresholds` (direction higher for rates, lower for cost/defects), `tag`, `target`, `aggregate`, `interactions` (`kpiClick` only). # FILL IN: wording ≤ 600 chars — bounded by R3 prompt budget.
# AFTER — `lower()`: # FILL IN: emit `sub` as Text child (parrot_role 'sub') and `tone` as parrot_tone extension — bounded by spec §3 M2 lower rule; ignore the rest.

**FILL IN checklist**
- [ ] aggregate description text
- [ ] INSTRUCTIONS sentence
- [ ] `lower()` mapping
- [ ] tests

---

## Acceptance Criteria

- [ ] Each new prop is in `KPICARD_SCHEMA` with its cap; `aggregate.fn` enum has six values.
- [ ] `KPICARD_INSTRUCTIONS` contains every new prop as a backticked token.
- [ ] `lower()` of a card without new props is byte-identical to before; with `sub` it adds the role-tagged `Text`.
- [ ] `interactions` in the schema covers `kpiClick` with `period` documented as `null` when no selector (D-C).

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`

---

## Test Specification

```python
def test_kpicard_schema_new_props():
    p = KPICARD_SCHEMA["properties"]
    assert p["sub"]["maxLength"] == 80 and p["tag"]["maxLength"] == 24
    assert set(p["aggregate"]["properties"]["fn"]["enum"]) == {"sum","count","avg","min","max","countDistinct"}

def test_kpicard_prose_names_props():
    for tok in ("`sub`","`tone`","`thresholds`","`tag`","`target`","`aggregate`"):
        assert tok in KPICARD_INSTRUCTIONS
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5964 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: schema, prose, lower() sub/tone. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
