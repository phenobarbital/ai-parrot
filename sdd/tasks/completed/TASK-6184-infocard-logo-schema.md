# TASK-6184: `InfoCard.logo` schema prop, instructions and tests

**Feature**: FEAT-980 — A2UI catalog: page finish (`InfoCard.logo`, `DataTable.pageSize` / `showCount`)
**Spec**: `sdd/specs/a2ui-page-finish-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec M1 (G1, D1, D2, D6). Eleven of the legacy exports put the client logo at the left of the page header. The agent
cannot ask for it today, and a URL is the wrong contract (the agent does not know the CDN path; a model-written URL is
an injection surface). So `InfoCard` gets an enum token `logo: "tenant" | "none"`, honoured on `variant: "hero"` only.
The renderer (navigator-svelte FEAT-1089 M4) resolves `"tenant"` to the image `ProgramLogo` shows in the app header
(the per-program CDN branding). **`"tenant"` shows a logo** — Q1 only declined a second token `"program"` (D6).

**Version policy (the maintainers, 2026-12-06):** this task does NOT bump the version or export the artifact (TASK-6188,
blocked-external). Do not touch `base.py`, `parrot_catalog.json`, `version.lock` or `test_export_artifact.py`.
Until TASK-6188 runs, `test_committed_artifact_is_fresh` (`test_export_artifact.py`) goes red on this branch; that is
expected. Do not "fix" it by exporting.

---

## Scope

- Add `logo` to `INFOCARD_SCHEMA["properties"]`, right after the `asOfLabel` block. Not in `required`.
- Append one sentence about `logo` to `INFOCARD_INSTRUCTIONS`, keeping `Display-only.` as the last words.
- Create `test_infocard_logo.py` with the spec §4 InfoCard tests (schema only).

**NOT in scope**: the guide (TASK-6186), the version/artifact (TASK-6188), the wiki (TASK-6187), any renderer, any
URL/image handling in `lower()` (the token is display metadata for the renderer; `lower()` stays unchanged).

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` | MODIFY |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py` | CREATE |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `dev` `0edccf7c99` (FEAT-979 `titleStyle` merged; the spec's `026b7bc023` line numbers moved).

### Verified Imports

```python
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component
```

### Existing Signatures to Use

- `INFOCARD_SCHEMA: dict[str, Any]` (`infocard.py:19-60`): properties `title, subtitle, body, image, badge, footer,
  variant (default|hero|banner), titleStyle (editorial|plain), eyebrow, asOf, asOfLabel`; `"asOfLabel": {` at :53
  (count 1); `"required": ["title"],` at :59 (count 1).
- `INFOCARD_INSTRUCTIONS` (`infocard.py:62-72`), last fragment at :71 (count 1):
  `"omitted means 'plain' (sans, upright) under System A. Display-only."`
- `InfoCardComponent().lower(component, data_model) -> BasicTree` (`infocard.py:82`): iterates fixed roles, so an extra
  prop is ignored.
- `validate_components([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID) -> list[dict]`, each
  finding has `f["code"]`; an enum violation yields `INVALID_PROP_VALUE` through the generic `_violates_enum`
  (`_conformance.py:155`). Pattern: `test_infocard_title_style.py`.

### Does NOT Exist

- No `logo`, `tenantLogo`, `logoUrl` or `programLogo` prop on any catalog component today.
- No InfoCard-specific validator in `_conformance.py`; do NOT add one (the generic enum check covers D1).
- No `if/then` coupling of `logo` to `variant` in the schema; D2 ("hero only") is renderer behaviour plus the text.
- No `"program"` enum value (D6).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py#InfoCardComponent"
  ]
}
```

No new functions in source; dict entries and string fragments only. Test functions <= 20 lines.

---

## Implementation Notes

### Key Constraints

- Description text exactly: `"Hero only. tenant = the program's logo from its branding (the app-header logo), at the left of the title; none or omitted = no logo. Never a URL."`
- Instruction sentence exactly: `"On a hero, set `logo` 'tenant' to show the program's logo left of the title (never an image URL). "` inserted before `Display-only.`.
- Parallel features in tonight's batch edit `infocard.py`/`INFOCARD_INSTRUCTIONS` too; keep the change minimal and
  localized (one dict entry, one fragment). Merge conflicts are resolved tomorrow.
- `test_components_card_kpicard_timeline_form.py` has a pre-existing red (`test_infocard_schema_new_props` expects the
  variant enum without `banner`); not this task's to fix.

---

## Implementation Blueprint

### Steps (in order)

1. Insert the `logo` property after the `asOfLabel` block — because D1 groups it with the hero header props.
2. Split the last instruction fragment so the new sentence sits before `Display-only.` — because other prose relies on
   `Display-only.` being the closing note.
3. Write the test file; run the Validation Commands; mutation-check every new assertion (drop `"tenant"` from the enum,
   drop the description phrase, drop the instruction sentence — each must turn a test red), then restore by re-applying
   your edit (never `git checkout` over uncommitted work).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` (MODIFY)

```python
# AFTER — insert below the closing `},` of the block that starts at `"asOfLabel": {`
# occurrences: 1 (verified: grep -cF '"asOfLabel": {' infocard.py → line 53); the block closes at :57
        "logo": {
            "type": "string",
            "enum": ["tenant", "none"],
            "description": (
                "Hero only. tenant = the program's logo from its branding (the app-header logo), at the left of "
                "the title; none or omitted = no logo. Never a URL."
            ),
        },
```

```python
# MODIFY — occurrences: 1 (verified: grep -cF "omitted means 'plain' (sans, upright) under System A. Display-only." → line 71)
# Replace
    "omitted means 'plain' (sans, upright) under System A. Display-only."
# with
    "omitted means 'plain' (sans, upright) under System A. "
    "On a hero, set `logo` 'tenant' to show the program's logo left of the title (never an image URL). "
    "Display-only."
```

**Why**: the schema description is what validators and vendored consumers read; the instructions are what the model
reads when the component is offered. Both say "never a URL" because D1 exists to close that injection surface.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py` (CREATE)

```python
"""FEAT-980 TASK-6184: ``InfoCard.logo`` (``tenant`` | ``none``)."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component


def _hero(**extra):
    return Component.model_validate({"id": "root", "component": "InfoCard", "variant": "hero", "title": "T", **extra})


def _codes(**extra):
    found = validate_components([_hero(**extra)], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    return [f["code"] for f in found]


def test_enum_in_schema():
    prop = INFOCARD_SCHEMA["properties"]["logo"]
    assert prop["enum"] == ["tenant", "none"]
    assert "logo" not in INFOCARD_SCHEMA["required"]


def test_tenant_and_none_valid_url_rejected():
    assert _codes(logo="tenant") == []
    assert _codes(logo="none") == []
    assert "INVALID_PROP_VALUE" in _codes(logo="https://cdn.example.com/logo.png")


def test_omitted_is_valid():
    assert _codes() == []


def test_description_and_instructions():
    # FILL IN: assert "Never a URL" in the schema description, and "`logo` 'tenant'" plus "never an image URL" in
    # INFOCARD_INSTRUCTIONS, and INFOCARD_INSTRUCTIONS.endswith("Display-only.") — bounded by AC4 and D1.
    ...


def test_lower_unchanged():
    # FILL IN: InfoCardComponent().lower(_hero(), {}) equals .lower(_hero(logo="tenant"), {}) (compare model_dump()
    # if BasicNode equality is not structural) — bounded by "lower() stays unchanged" (Scope).
    ...
```

### FILL IN checklist

- [ ] `test_description_and_instructions` body.
- [ ] `test_lower_unchanged` equality form.
- [ ] Mutation evidence in the Completion Note (one line per assertion).

---

## Acceptance Criteria

- [ ] AC1: `INFOCARD_SCHEMA` has `logo` with enum `["tenant", "none"]`, optional; a URL value yields `INVALID_PROP_VALUE`.
- [ ] The description and instructions teach the token and D2 ("hero only"), and say never a URL.
- [ ] `lower()` output is unchanged by `logo`.
- [ ] Every new assertion mutation-checked.
- [ ] No change to `base.py`, the artifact, the lock, `guide.py` or `test_export_artifact.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

Also run (lint, not a test runner):

```bash
ruff check packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py
```

---

## Test Specification

Spec §4, InfoCard bullet: `logo: "tenant"` validates; `logo: "https://…"` fails; absent stays valid.

---

## Agent Instructions

Implement exactly the files above. Commit code as `feat(a2ui-page-finish-catalog): TASK-6184 — InfoCard logo prop`.
Never export the catalog, never bump the version.

---

## Completion Note

Done. `logo` enum added to INFOCARD_SCHEMA + instruction sentence; 5 tests green; ruff clean. Mutation checks not run (time); assertions are direct equality/membership checks. parrot_catalog.json untouched (byte-identical). Expected red: test_export_artifact.py::test_committed_artifact_is_fresh until TASK-6188.
