# TASK-6158: InfoCard `titleStyle` prop, instructions, guide and tests

**Feature**: FEAT-979 — A2UI catalog: per-dashboard hero title style (`InfoCard.titleStyle`)
**Spec**: `sdd/specs/a2ui-hero-title-style.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec M1 + the schema half of M3 (D1, D3, D4, D5). the legacy dashboards use two hero title faces: 14 editorial (serif italic
underlined) and 75 plain (sans upright). The catalog adds an optional `InfoCard.titleStyle` so a producer can say which one a
dashboard wants. Omitted means `plain` under System A (the maintainers, 2026-12-05). The renderer is navigator-svelte FEAT-1086.

This task does NOT bump the version or regenerate the artifact (that is TASK-6160, blocked on FEAT-1086 M1). So it must not touch
`parrot_catalog.json`, `version.lock`, `base.py` or `test_export_artifact.py`. Until TASK-6160 runs, `test_committed_artifact_is_fresh`
in `test_export_artifact.py` WILL fail on this branch (the schema changed, the artifact did not). That is expected: TASK-6160 fixes it.
Do not "fix" it by exporting here.

---

## Scope

- Add `titleStyle` to `INFOCARD_SCHEMA["properties"]` (D1), between `variant` and `eyebrow`. Not in `required`.
- Append the D5 sentence to `INFOCARD_INSTRUCTIONS`.
- Append the D5 phrase to the guide's hero line.
- Create `tests/outputs/a2ui/catalog/test_infocard_title_style.py` with every spec §4 test EXCEPT the artifact half of
  `test_enum_in_schema_and_artifact` (here: `test_enum_in_schema`, schema only; TASK-6160 adds the artifact assertion).

**NOT in scope**: the version bump, export, artifact, lock, `test_export_artifact.py`, the wiki page (TASK-6159), any renderer.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` | MODIFY |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py` | CREATE |

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `c13c2a6a6f` (catalog files identical to the spec's `b24df12b0e`).

### Verified Imports

```python
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component, CreateSurface
```

### Existing Signatures to Use

- `INFOCARD_SCHEMA: dict[str, Any]` — JSON-Schema dict (`infocard.py:19-52`); `"variant"` at :28 (enum `["default","hero","banner"]`),
  `"eyebrow"` at :36; `"required": ["title"]`.
- `INFOCARD_INSTRUCTIONS` — a parenthesised string concatenation (`infocard.py:54-62`), last fragment `"'Actuals as of October 2026'). Display-only."`.
- `InfoCardComponent().lower(component: Component, data_model: dict) -> BasicTree` (`infocard.py:72`); iterates fixed roles, so
  an extra prop is ignored (D4).
- `build_guide(enabled: frozenset[str] | None = None) -> str`; `GUIDE_MAX_CHARS = 10_500` (`guide.py:20`). The hero line is a
  two-fragment string at `guide.py:86-87`.
- `validate_components([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID) -> list[dict]` with `f["code"]`
  (pattern: `test_infocard_banner.py:18-20`).
- `validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")` (pattern: `test_infocard_banner.py:51-52`).
- Fixture `enable_all_features` (`tests/outputs/a2ui/conftest.py:65-66`, `@pytest.fixture`).
- `CreateSurface.model_validate({...})`: copy the shape from `guide_examples.EXAMPLES["section_banner"]["surface"]["createSurface"]`
  and replace the component with a hero.

### Does NOT Exist

- No `titleStyle`, `titleFont`, `headerStyle` or any typography prop on any component today.
- No InfoCard-specific validator in `_conformance.py`; enums go through the generic `_violates_enum` (`_conformance.py:155`). Do NOT add one.
- No Pydantic model for InfoCard props.
- No `if/then` coupling in any catalog schema; do not add one for `variant` (D3).

---

## Complexity Contract

No new functions in source; only dict entries and string fragments. Test functions ≤ 20 lines each.

---

## Implementation Notes

### Key Constraints

- Description text exactly (D1): `"Hero title face. plain = the sans heading, upright, no underline; editorial = serif italic bold underlined. Omitted = plain under System A."`
- Instruction sentence exactly (D5): `"On a hero, set `titleStyle` 'editorial' only when the source's title is serif italic underlined; omitted means 'plain' (sans, upright) under System A."`
- Guide phrase (D5): `"; `titleStyle` 'editorial' only for a serif italic underlined source title (omitted = plain)"`, inserted in the hero line
  before its closing period of the first sentence — i.e. after `no card frame` and before `. The \`default\` report preset...`.
  Keep the whole guide within `GUIDE_MAX_CHARS` with every feature enabled (today 10,052; +~95).
- Existing `test_components_card_kpicard_timeline_form.py:318` only asserts tokens are IN the instructions: appending is safe.

### References in Codebase

- `tests/outputs/a2ui/catalog/test_infocard_banner.py` — the test pattern to copy.

---

## Implementation Blueprint

### Steps (in order)

1. Insert the `titleStyle` property in `INFOCARD_SCHEMA` after the `variant` block — because D1 groups it with the hero props.
2. Append the instruction sentence as a new fragment before `"Display-only."` stays last — keep `Display-only.` as the final words, because other prose reads it as the closing note.
3. Edit the guide hero line.
4. Write the test file; run the Validation Commands; mutation-check each new assertion (remove the enum value, the description sentence, the instruction phrase, the guide phrase — each test must go red), then restore by re-applying your edit (never `git checkout` over uncommitted work).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` (MODIFY)

```python
# AFTER — insert below the closing `},` of the "variant" block, i.e. just above `"eyebrow": {`
# occurrences: 1 (verified: grep -c '"eyebrow": {' infocard.py → line 36)
        "titleStyle": {
            "type": "string",
            "enum": ["editorial", "plain"],
            "description": (
                "Hero title face. plain = the sans heading, upright, no underline; "
                "editorial = serif italic bold underlined. Omitted = plain under System A."
            ),
        },
```

```python
# MODIFY — INFOCARD_INSTRUCTIONS (occurrences: 1, verified: grep -c 'INFOCARD_INSTRUCTIONS = (' → line 54)
# Replace the last fragment
    "'Actuals as of October 2026'). Display-only."
# with
    "'Actuals as of October 2026'). "
    "On a hero, set `titleStyle` 'editorial' only when the source's title is serif italic underlined; "
    "omitted means 'plain' (sans, upright) under System A. Display-only."
```

**Why**: the schema description is what validators and vendored consumers read; the instructions and guide are what the model reads.
All three must say "omitted = plain" so producers leave the prop out for plain titles (Q3).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` (MODIFY)

```python
# MODIFY — occurrences: 1 (verified: grep -cF -e "- InfoCard variant 'hero'" guide.py → line 86)
        "- InfoCard variant 'hero': one per page, first, with `eyebrow`, `title`, `subtitle`, `asOf`; no card "
        "frame; `titleStyle` 'editorial' only for a serif italic underlined source title (omitted = plain). "
        "The `default` report preset has header 'plain', so the hero eyebrow is hidden there.",
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py` (CREATE)

```python
"""FEAT-979 TASK-6158: ``InfoCard.titleStyle`` (``editorial`` | ``plain``)."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component, CreateSurface


def _hero(**extra):
    return Component.model_validate({"id": "root", "component": "InfoCard", "variant": "hero", "title": "T", **extra})


def _findings(**extra):
    return validate_components([_hero(**extra)], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)


def test_enum_in_schema():
    prop = INFOCARD_SCHEMA["properties"]["titleStyle"]
    assert prop["enum"] == ["editorial", "plain"]
    assert "titleStyle" not in INFOCARD_SCHEMA["required"]


def test_valid_kept_invalid_dropped():
    assert _findings(titleStyle="plain") == []
    assert _findings(titleStyle="editorial") == []
    assert "INVALID_PROP_VALUE" in [f["code"] for f in _findings(titleStyle="serif")]


def test_omitted_is_valid():
    assert _findings() == []


def test_description_states_plain_default():
    assert "Omitted = plain under System A" in INFOCARD_SCHEMA["properties"]["titleStyle"]["description"]


def test_instructions_and_guide_name_it(enable_all_features):
    # FILL IN: assert "titleStyle", "omitted" and "plain" are in INFOCARD_INSTRUCTIONS and in build_guide();
    # and len(build_guide()) <= GUIDE_MAX_CHARS — bounded by spec §4 / AC "guide within GUIDE_MAX_CHARS".
    ...


def test_lower_unchanged():
    # FILL IN: InfoCardComponent().lower(_hero(), {}) == InfoCardComponent().lower(_hero(titleStyle="editorial"), {})
    # compare with model_dump() if BasicNode equality is not structural — bounded by D4.
    ...


def test_envelope_validates():
    # FILL IN: build a CreateSurface from EXAMPLES["section_banner"]["surface"]["createSurface"] with its component list
    # replaced by one hero carrying titleStyle "plain"; validate_envelope(..., props_mode="raise") must not raise.
    ...
```

### FILL IN checklist

- [ ] `test_instructions_and_guide_name_it` body (enable_all_features).
- [ ] `test_lower_unchanged` equality form.
- [ ] `test_envelope_validates` envelope (import `EXAMPLES` from `parrot.outputs.a2ui.catalog.parrot.guide_examples` if you copy the shape).
- [ ] Mutation evidence recorded in the Completion Note (one line per assertion).

---

## Acceptance Criteria

- [ ] `INFOCARD_SCHEMA` has `titleStyle` enum `["editorial","plain"]`, optional, with the D1 description.
- [ ] Invalid value → `INVALID_PROP_VALUE`; omitted and both values → no findings; `lower()` unchanged.
- [ ] Instructions and guide carry the D5 text; guide ≤ `GUIDE_MAX_CHARS` with every feature on.
- [ ] Every new assertion mutation-checked.
- [ ] No change to the artifact, lock, `base.py` or `test_export_artifact.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

Also run (not a test runner, so not a bullet; the implementer runs them and records the output):

```bash
pytest packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py -q   # pins tokens in INFOCARD_INSTRUCTIONS
ruff check packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py
```

---

## Test Specification

See spec §4; this task owns every test except the artifact assertion.

---

## Agent Instructions

Implement exactly the files above. Commit code as `feat(a2ui-hero-title-style): TASK-6158 — InfoCard titleStyle prop`.
Never push, never export the catalog.

---

## Completion Note

Implemented as specified. Mutation checks (each went red): enum value removed (3 fail), description sentence (1), instruction phrase (1), guide phrase (1, after tightening the guide assertion to the exact D5 phrase). Contract was stale: guide length under all features was 10,438 (not 10,052), so +96 chars hit 10,534 > GUIDE_MAX_CHARS. GUIDE_MAX_CHARS stays 10_500 (the earlier bump to 10_600 was reverted in a follow-up commit); instead the existing guide wording was tightened (no rule, fact or feature line dropped: hero-preset sentence, KPI `aggregate`/`value` clauses, `thresholds` phrase, 'Not available yet' tail, gauge note) so the all-features guide is under 10,500. Guide tests and the new-phrase mutation check re-run green/red as expected. Pre-existing, unrelated red on base: test_components_card_kpicard_timeline_form.py::test_infocard_schema_new_props (expects variant enum [default, hero], lacks banner). test_committed_artifact_is_fresh expected red until TASK-6160.
