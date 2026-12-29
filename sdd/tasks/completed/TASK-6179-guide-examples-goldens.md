# TASK-6179: M4: gated guide text, E-tabs / E-select examples and shared goldens

**Feature**: FEAT-983 — A2UI catalog — drill, tabs and selection phases
**Spec**: `sdd/specs/a2ui-catalog-drill-navigation.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6178
**Assigned-to**: unassigned

---

## Context

Spec §2 D8, D10, §3 Module 4. Guide text for the drill, tabs and selection sections (shown only when each gate opens), two new examples (`requires {"tabs"}` Pokemon Incident shape; `requires {"selection"}` Directory/Speed to Hire shape) and their goldens in `fixtures/agent_output/valid/` for navigator-svelte to vendor byte-identical (FEAT-1090 TASK-6138).

---

## Scope

- `guide.py`: `drillInto` one-liner mentions `aggregate` and that a drillable chart binds ungrouped rows carrying every level column; `select` one-liner mentions `context` and `/$selection/`; keep the always-on `back` line byte-identical (its change is TASK-6180).
- `chart.py`: gated prose `⟦drill|…⟧` in `CHART_INSTRUCTIONS` for the row-level-data rule.
- `guide_examples.py`: `tabs_detail` and `select_detail` examples; E4 unchanged (Q2: show `aggregate` only if first-shot needs it).
- Goldens: `valid/tabs_detail.json`, `valid/select_detail.json`, `expected.json` entries.
- `test_guide.py`: gated sections appear only with their flag; budget holds in every phase.

**NOT in scope**: raising GUIDE_MAX_CHARS (forbidden); opening gates; the `back` line (TASK-6180).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY | gated one-liners |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | gated drill prose in CHART_INSTRUCTIONS |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | tabs_detail + select_detail examples |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/valid/tabs_detail.json` | CREATE | golden |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/valid/select_detail.json` | CREATE | golden |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/expected.json` | MODIFY | new valid entries |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | gated sections + budget |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the `dev` clone at `712a2ba002`, 2026-12-06. Use these exact names; grep anything not listed.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES   # guide.py:16
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix       # guide.py:15
```

### Existing Signatures to Use
```python
# parrot/guide.py
GUIDE_MAX_CHARS: Final[int] = 10_500   # :20 — NEVER raise
_REACTION_TEXT: Final[dict[str, str]]   # :29-44; select :36, drillInto :41, selectTab :42, back :43 (always-on with overlays)
def _reaction_section(enabled, reactions) -> str   # :104
def build_guide(enabled: frozenset[str] | None = None) -> str   # :165

# parrot/guide_examples.py
def _doc(components: list[dict[str, Any]], data_model: dict[str, Any]) -> dict[str, Any]   # :32
EXAMPLES: Final[dict[str, dict[str, Any]]] = {   # :167
    "chart_drill": {  "requires": frozenset({"drill"}), "surface": _doc([...]) }   # :317-335

# parrot/_interactions.py — gated prose syntax for INSTRUCTIONS
_GATED_PROSE = re.compile(r"\u27e6([a-z0-9*!+-]+)\|(.*?)\u27e7", re.DOTALL)   # :415

# tests/outputs/a2ui/conftest.py — fixtures phase1 (:27), enable_all_features (:66)
# tests: test_guide.py:23-29 budget tests (all features / every phase)
```

### Does NOT Exist
- ~~examples with `requires {"tabs"}` or `{"selection"}`~~ — none exist yet.
- ~~raising `GUIDE_MAX_CHARS`~~ — forbidden tonight; fit by trimming wording.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/valid/tabs_detail.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/valid/select_detail.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/expected.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py#build_guide",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py#GUIDE_MAX_CHARS",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py#EXAMPLES",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#render_instructions"
  ]
}
```

---

## Implementation Notes

- Everything this task adds is gated (only printed with drill/tabs/selection open), so with the production gate the guide — and the artifact's `instructions` — is unchanged. **Artifact invariant (tonight's version policy):** with the production gate (`ENABLED_FEATURES` unchanged) the exported catalog must stay byte-identical, so `test_export_artifact.py::test_committed_artifact_is_fresh` stays green without regenerating the artifact or bumping the version. If your change alters the export, stop and report.
- Budget: `test_guide_budget(enable_all_features)` builds the guide with every feature on; adding two examples there must fit 10,500 chars — later-phase examples already print without `dataModel` (`_printable`, :134-139); trim wording before anything else.
- Goldens are the example surfaces serialized exactly like the existing `valid/chart_drill.json` (compare formatting byte-for-byte); they must validate with zero findings with their flags on (`test_agent_output_golden.py`).
- A `select_detail` example exercises `context` and a Text bound to `/$selection/<scope>/<key>`.
- Parallel features tonight (ai-parrot FEAT-980 page-finish-catalog, FEAT-981 photo-gallery, FEAT-982 map-regions, FEAT-984 micro-charts) also edit `_interactions.py`, `_conformance.py`, `chart.py`, `guide.py`/`guide_examples.py` and share the GUIDE_MAX_CHARS budget; keep the change minimal and localized — merge conflicts are resolved tomorrow.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the gated one-liners and the gated chart prose — *why*: D8.
2. Add the two examples — *why*: D8/D10.
3. Write the goldens + expected.json — *why*: cross-repo parity (D10).
4. Extend test_guide.py and measure the budget in every phase — *why*: GUIDE_MAX_CHARS is fixed.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` (MODIFY)
```python
# occurrences: 1 — :41 REPLACE with:
    "drillInto": "`drillInto` {value, widget?}: one level down a chart with `drill` (bind ungrouped rows with every level column; `aggregate` default sum).",
# occurrences: 1 — :36 REPLACE with:
    "select": "`select` {scope, key, context?}: read at /$selection/<scope>/key|<ctx>; Esc or same key clears.",
# FILL IN: trim to fit GUIDE_MAX_CHARS with every feature on — do NOT touch :43 (`back`, always-on)
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` (MODIFY)
```python
# AFTER the chart_drill entry (verified: guide_examples.py:317-335), insert:
    # E-tabs — kpi click opens the detail tab (Pokemon Incident shape).
    "tabs_detail": {
        "requires": frozenset({"tabs"}),
        "surface": _doc(
            [
                # FILL IN: KPICard 'k' with interactions.kpiClick: selectTab{tabs:'t', index:1}; Tabs 't' with two tabs
                # (summary, detail) whose children exist — bounded by D7 (literal index < tab count)
            ],
            {},
        ),
    },
    # E-select — row click selects an entity shown in-page via /$selection/ (Directory shape).
    "select_detail": {
        "requires": frozenset({"selection"}),
        "surface": _doc(
            [
                # FILL IN: DataTable 'stores' rowClick: select{scope:'store', key:{path:'/$event/rowKey'},
                # context:{name:{path:'/$event/row/name'}}}; Text bound to {path:'/$selection/store/name'} — D5
            ],
            {},
        ),
    },
```

### FILL IN checklist
- [ ] one-liner trims — GUIDE_MAX_CHARS
- [ ] gated CHART_INSTRUCTIONS prose
- [ ] two example bodies
- [ ] goldens + expected.json
- [ ] test_guide additions

---

## Acceptance Criteria

- [ ] Gated sections/examples appear only with their flag; the production-gate guide is byte-identical to before.
- [ ] `len(build_guide())` ≤ GUIDE_MAX_CHARS with every feature on and in every phase; the constant is unchanged.
- [ ] The new goldens validate with zero findings with their flags on; `expected.json` and the directory agree.
- [ ] Every new assertion mutation-checked.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py (extend)
def test_gated_sections_drill_tabs_selection(monkeypatch): ...   # FILL IN: each flag alone shows only its text/example
```

---

## Agent Instructions

1. Work in the FEAT-983 worktree (`parrot sdd worktree ensure --slug a2ui-catalog-drill-navigation --feature-id FEAT-983`), never on `dev`.
2. Check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-drill-navigation.json`; mark this task `in-progress`.
3. Re-verify the Codebase Contract (grep each anchor; a count of 0 is drift: stop and report).
4. Start from the Implementation Blueprint, complete every `FILL IN`, never change a fixed signature or path.
5. Run the Validation Commands; mutation-check every new assertion (revert the line, see red, restore by
   re-applying the edit, never `git checkout`).
6. Commit only the files listed above; close with `parrot sdd task close TASK-6179 a2ui-catalog-drill-navigation verified`; fill in the
   Completion Note.
7. Activate the project venv first; run only the listed test files (never a full-suite pytest). `ruff check` the touched files.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback, no coder MCP)
**Date**: 2026-12-06
**Notes**:
- Added gated chart prose `⟦drill|…⟧` in `CHART_INSTRUCTIONS` (row-level data rule, `levels[0] == x`, `aggregate`); `select` one-liner now names `context?` and `/$selection/`; goldens `valid/tabs_detail.json` and `valid/select_detail.json` (generated from `EXAMPLES`, same serialization as `chart_drill.json`) + two `expected.json` entries (NEW baseline entries, no existing entry changed).
- **BUDGET DECISION FOR THE MAINTAINERS**: the all-features guide was already ~10,489 of `GUIDE_MAX_CHARS` = 10,500 before this task, and everything else in it is production text that is also in the committed artifact, so trimming it would change `parrot_catalog.json` (forbidden tonight). The two new examples (~1.2k chars printed) therefore cannot be printed: both carry `"guide": False` (fixture-only, still validated by the golden tests). The `drillInto` one-liner is left unchanged (the row-level/aggregate wording lives in the gated chart prose instead), and the `select` line was shortened to `read at /$selection/` to stay at 10,499. The constant was NOT raised. Tomorrow: either raise the budget or trim production wording in the version-sequenced export, then flip `guide` back on for both examples.
- `test_the_gate_is_closed_by_default_so_phase1_fixtures_use_the_fixture` (test_agent_output_golden.py:101) is red on this branch independent of this feature (it asserts the production gate is `{cross-filter, filterbar-v2}` but production already opens overlays/nested-grouping); not touched.
- Pre-existing ruff B905 in guide_examples.py left alone. Artifact unchanged; test_export_artifact green. Mutation-checked.

**Deviations from spec**: examples not printed in the guide (budget, see above); drillInto one-liner not extended.
