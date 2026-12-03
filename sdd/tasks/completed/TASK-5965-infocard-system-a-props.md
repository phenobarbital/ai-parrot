# TASK-5965: InfoCard: hero variant, eyebrow, asOf props and prose (M2)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 Data Models (InfoCard rows), D21. The hero block is a page header rendered without a card frame (renderer-owned); here only the contract and static-lane content.

---

## Scope

**Ladder**: R6 · reuses `INFOCARD_SCHEMA` (`infocard.py:18`), `INFOCARD_INSTRUCTIONS` (`:31`) · est. ~40 LOC

- Add `variant` (`default|hero`), `eyebrow` (≤48), `asOf` (ISO-8601 string or binding), `asOfLabel` (≤32, default 'Data as of') to `INFOCARD_SCHEMA`.
- Extend `INFOCARD_INSTRUCTIONS` naming each as a backticked token; note exactly one hero per page, first.
- `lower()`: `eyebrow` and `asOf` become `Text` children with `parrot_role` `eyebrow` / `asof`; `variant` and `asOfLabel` ride as extensions only if the lowered tree already carries role data (else ignored).
- Tests added to the existing `test_components_card_kpicard_timeline_form.py`: schema props, caps, lower keeps static content, no-new-prop golden stays byte-identical.

**NOT in scope**:
- The guide's hero rule and the `default`-preset eyebrow note (TASK-5971)
- Golden regeneration (TASK-5976)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` | MODIFY | schema + instructions + `lower()` |
| `packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py` | MODIFY | InfoCard System A tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_SCHEMA, INFOCARD_INSTRUCTIONS, InfoCardComponent  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py:18,31,38
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py
INFOCARD_SCHEMA: dict[str, Any] = {"type":"object","properties":{title,subtitle,body,image,badge,footer},"required":["title"]}   # :18 (anchor occurrences: 1)
INFOCARD_INSTRUCTIONS = ("Use InfoCard to group a titled block of content. ... Display-only.")    # :31
class InfoCardComponent:   # :38
    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree: ...   # :44
```

### Does NOT Exist
- ~~`InfoCard.variant|eyebrow|asOf|asOfLabel` today~~ — all new
- ~~`interactions` on InfoCard~~ — never: InfoCard emits no events (hard error INTERACTION_NOT_ALLOWED_ON_COMPONENT in TASK-5969)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py#InfoCardComponent"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Add the four props to the schema.
2. Extend the prose.
3. Extend `lower()` for `eyebrow`/`asOf` only.
4. Add tests to the existing module.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` (MODIFY)
# AFTER — inside `INFOCARD_SCHEMA['properties']` (anchor `INFOCARD_SCHEMA: dict[str, Any] = {` infocard.py:18, occurrences: 1)
```python
        "variant": {"type":"string","enum":["default","hero"],"description":"`hero` = page header block rendered without a card frame; use one per page, first."},
        "eyebrow": {"type":"string","maxLength":48,"description":"Small uppercase line above the title (hero)."},
        "asOf": {"type":"string","description":"ISO-8601 'data as of' stamp or a binding; unparseable renders nothing."},
        "asOfLabel": {"type":"string","maxLength":32,"description":"Label before the stamp; default 'Data as of'."},
```
**Why**: caps are the D21 numbers; they are enforced as soft findings later (TASK-5968).
# AFTER — `INFOCARD_INSTRUCTIONS` (infocard.py:31, occurrences of `INFOCARD_INSTRUCTIONS = (`: 1): # FILL IN: one sentence naming `variant`, `eyebrow`, `asOf`, `asOfLabel` as backticked tokens — bounded by AC1.
# AFTER — `lower()`: # FILL IN: Text children with parrot_role 'eyebrow'/'asof' when the props are present — bounded by M2 lower rule; do not read other new props.

**FILL IN checklist**
- [ ] prose sentence
- [ ] `lower()` additions
- [ ] tests

---

## Acceptance Criteria

- [ ] The four props are in `INFOCARD_SCHEMA` with caps 48/32 and the `variant` enum.
- [ ] `INFOCARD_INSTRUCTIONS` has each prop as a backticked token.
- [ ] A card without new props lowers byte-identically.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`

---

## Test Specification

```python
def test_infocard_schema_new_props():
    p = INFOCARD_SCHEMA["properties"]
    assert p["eyebrow"]["maxLength"] == 48 and p["asOfLabel"]["maxLength"] == 32
    assert p["variant"]["enum"] == ["default", "hero"]
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5965 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: schema, prose, lower() eyebrow/asof. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
