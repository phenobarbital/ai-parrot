---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, system-a, fidelity, infocard, legacy-dashboards]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.outputs.a2ui.catalog.parrot.infocard]
---

# Feature Specification: A2UI catalog — per-dashboard hero title style (`InfoCard.titleStyle`)

**Feature ID**: FEAT-979 (reserved at `dev` `b24df12b0e`, label `a2ui-hero-title-style`)
**Date**: 2026-12-05 (rev 0.3)
**Author**: Claude (for the maintainers, who approved opening this spec on 2026-12-05: "si claro")
**Status**: approved (the maintainers, 2026-12-06)
**Target version**: `parrot-catalog@1.7.0`
**Counterparts**:
- **navigator-svelte FEAT-1086** `a2ui-hero-title-style` renders the prop. It lands **before** this repo exports it (its M1), and
  re-vendors `1.7.0` afterwards (its M2). Sequencing rule as FEAT-977: export only after the renderer is merged.
- **report-builder**: automatic once FEAT-38 (`sdd/specs/a2ui-system-a-vocabulary.spec.md`) adds `InfoCard.titleStyle` to its
  `TAUGHT_PROPS` and re-vendors `1.7.0` — a follow-up line, not designed here.

**Anchors.** Every `path:NN` is verified on ai-parrot `origin/dev` `b24df12b0e`; the catalog files are byte-identical to
`0a0ce7b66a` (merge of #2293, catalog `1.6.0`). `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`; `T` =
`packages/ai-parrot/tests/outputs/a2ui`.

---

## 1. Motivation & Business Requirements

### Problem Statement

navigator-svelte's System A look renders every hero title in Georgia, italic, bold and underlined (navigator-svelte
`a2ui-visual-system-a` D9/Q3, `InfoCard.svelte:113-119`). The troc pilot of 5 Dec 2026 showed that the legacy troc dashboard uses a
sans, upright, non-underlined title (fieldsync `artifacts/legacy-pilot/troc-0.jpg`, `rb-run/gaps.md` row 1). Making the title sans
for everyone would break the dashboards that do use the Georgia title. The catalog has no way to say which title a dashboard
wants.

**Survey of the legacy 89 exported dashboards** (fieldsync `artifacts/legacy-dashboards-audit/export-for-legacy-reports/*.html`, page title
rule = `.page-title` or `h1`, 5 Dec 2026):

| Title style | Dashboards | CSS |
|---|---|---|
| **Editorial**: Georgia, italic, bold, underlined | **14** — 11 via `.page-title` (client attendee-survey, compliance-audits ×2, market-performance, retail-events ×2, sales-performance, visits-performance; pokemon labor-billing ×2, last-13-months) and 3 via `h1` (flex roadshows export, hr employee-roster export, retail-stores export) | `font-family: Georgia, 'Times New Roman', serif; font-style: italic; font-weight: 700; text-decoration: underline` (`font: italic bold 22px Georgia,serif` in the 3 `h1`) |
| **Plain**: the page's sans face, upright, no underline | **75** — including *Speed to Hire* (`12b03cc3`) and *Regions* (`12a89044`) | `.top-row h1 { font-size: 26px; font-weight: 700; letter-spacing: -0.01em }` is the common rule; of the 71 plain title rules found, 61 are weight 700 and 60 set a negative letter-spacing; none uses `text-transform` |

No third style exists. Two values cover every dashboard.

### Goals

- **G1** `InfoCard` gains an optional `titleStyle: "editorial" | "plain"` for the `hero` variant.
- **G2** Omitted = `plain` under System A (the maintainers, 2026-12-05: the System A default becomes plain; `editorial` is opt-in). The
  catalog states this in the prop description, the instructions and the guide. The renderer side, which supersedes
  navigator-svelte `a2ui-visual-system-a` D9/Q3, is FEAT-1086.
- **G3** The catalog instructions and the guide teach it in one short phrase: pick the style that matches the source's title.
- **G4** `parrot-catalog@1.7.0` exported; version guard passes; re-vendor proven on scratch copies of navigator-svelte and
  report-builder.

### Non-Goals

- Implementing the System A default in the renderer (FEAT-1086 does: plain = sans, upright, 700, 26px, −0.01em, text colour;
  editorial = Georgia italic 700 underlined, `--primary`).
- Title font size, colour or case as catalog props; the banner/default variants' titles.
- Any renderer work (FEAT-1086) or report-builder work (FEAT-38 follow-up).
- A surface-level theme token: rejected, see D2.

---

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| D1 | **Prop.** `INFOCARD_SCHEMA.properties.titleStyle = {"type": "string", "enum": ["editorial", "plain"], "description": "Hero title face. plain = the sans heading, upright, no underline; editorial = serif italic bold underlined. Omitted = plain under System A."}`. Not in `required`. | Two values, from the survey; names confirmed by the maintainers (2026-12-05). They describe the look, not a font, so a renderer maps them to its own tokens. Omitted = plain because 75 of 89 dashboards are plain. |
| D2 | **On the InfoCard, not a theme/surface token.** | The catalog is producer- and host-agnostic; theme tokens (`look`, `header`) are report-builder/svelte host concepts. One hero per page means the prop is per-dashboard in practice. |
| D3 | **Only meaningful on `variant: "hero"`.** The schema does not couple it to `variant` (no `if/then`, which the conformance enum checker does not read); the description and instructions say "hero", and renderers ignore it elsewhere. Conformance: the existing generic enum check (`_violates_enum`, `CAT/_conformance.py:155`) drops an invalid value with `INVALID_PROP_VALUE`, exactly as for `variant` (`T/catalog/test_infocard_banner.py:27-29`). | No new validator code; same soft-drop behaviour as every other enum. |
| D4 | **`lower()` unchanged.** The Basic Catalog tree (`CAT/parrot/infocard.py:72-93`) has no typography; Basic renderers ignore the prop. | Display-only hint for parrot renderers. |
| D5 | **Teaching.** `INFOCARD_INSTRUCTIONS` (`:54-62`) appends: "On a hero, set `titleStyle` 'editorial' only when the source's title is serif italic underlined; omitted means 'plain' (sans, upright) under System A." The guide's hero line (`CAT/parrot/guide.py:86-87`) appends "; `titleStyle` 'editorial' only for a serif italic underlined source title (omitted = plain)". | `build_guide()` with every feature on is 10,052 of `GUIDE_MAX_CHARS` 10,500 (`guide.py:20`) today; the guide addition is ~95 chars. |
| D6 | **Version `1.7.0`** (`CAT/base.py:56`), first task; artifact and lock regenerated with `export --write`, never hand-edited. | A new optional prop changes the schema hash; `check_catalog_version.py` requires a strictly greater version. |
| D7 | **Export after the renderer.** The task that bumps and exports runs only after navigator-svelte FEAT-1086 M1 is merged on its `dev`. | FEAT-977 rule: no prop is offered before a renderer draws it. |

---

## 3. Module Breakdown

| Module | Files | Content |
|---|---|---|
| M1 Schema, instructions, guide | `CAT/parrot/infocard.py`, `CAT/parrot/guide.py` | D1, D5 |
| M2 Version and export | `CAT/base.py`, `CAT/parrot/spec/parrot_catalog.json`, `CAT/parrot/spec/version.lock` (generated) | D6 |
| M3 Tests | `T/catalog/test_infocard_title_style.py` (new); `T/catalog/test_export_artifact.py:49` (1.7.0) | §4 |
| M4 Docs | `wiki/outputs/a2ui-system-a-and-interactions.md` | one paragraph: the prop, the two values, the survey counts, omitted = plain under System A |

---

## 4. Test Specification

`T/catalog/test_infocard_title_style.py` (pattern of `test_infocard_banner.py`):
- `test_enum_in_schema_and_artifact`: `INFOCARD_SCHEMA["properties"]["titleStyle"]["enum"] == ["editorial", "plain"]`; the
  exported artifact's InfoCard has the same prop; `titleStyle` not in `required`.
- `test_valid_kept_invalid_dropped`: `validate_components` on a hero with `titleStyle: "plain"` → no findings; `"serif"` →
  `INVALID_PROP_VALUE`.
- `test_omitted_is_valid`: a hero without `titleStyle` has no findings (G2).
- `test_description_states_plain_default`: the schema description contains "Omitted = plain under System A".
- `test_instructions_and_guide_name_it`: `"titleStyle"` and "omitted" + "plain" in `INFOCARD_INSTRUCTIONS` and in `build_guide()`;
  `len(build_guide()) <= GUIDE_MAX_CHARS` with every feature enabled (`T/conftest.py` `enable_all_features`).
- `test_lower_unchanged`: `InfoCardComponent().lower` of a hero with and without `titleStyle` produce equal trees.
- `test_envelope_validates`: `validate_envelope` accepts a `createSurface` with a `titleStyle: "plain"` hero.

Updated: `T/catalog/test_export_artifact.py:49` → `"parrot-catalog@1.7.0"`.

Mutation-check every new assertion once (remove the enum value / the default sentence in the description / the instruction or guide phrase / revert the version; each test goes red).

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py
markers: none

### Validation Commands

```bash
pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py \
  packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py \
  packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py \
  packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py \
  packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q
python -m parrot.outputs.a2ui.catalog.export --check "$PWD/packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"
python scripts/a2ui/check_catalog_version.py --base-commit "$(git merge-base HEAD origin/dev)"
```

---

## 5. Acceptance Criteria

- [ ] `InfoCard.titleStyle` (`editorial` | `plain`) in the schema and the exported artifact; optional.
- [ ] Invalid values are dropped with `INVALID_PROP_VALUE`; omitted is valid; `lower()` unchanged.
- [ ] Instructions and guide name it; guide within `GUIDE_MAX_CHARS` with every feature on.
- [ ] `parrot-catalog@1.7.0` exported, lock regenerated, version guard passes, `export --check` clean.
- [ ] Exported only after navigator-svelte FEAT-1086 M1 is merged (recorded in the export task's Completion Note).
- [ ] Re-vendor proven on scratch copies of navigator-svelte and report-builder (`scripts/a2ui/revendor.py`).
- [ ] No existing valid fixture becomes invalid; docs page updated.

---

## 6. Codebase Contract (verified on `origin/dev` `b24df12b0e`)

### Edit Sites (`grep -c` = 1 for every anchor)

| File | Anchor | Line |
|---|---|---|
| `CAT/parrot/infocard.py` | `"variant": {` | 28 |
| `CAT/parrot/infocard.py` | `"eyebrow": {` | 36 |
| `CAT/parrot/infocard.py` | `INFOCARD_INSTRUCTIONS = (` | 54 |
| `CAT/parrot/guide.py` | `- InfoCard variant 'hero'` | 86 |
| `CAT/base.py` | `PARROT_CATALOG_VERSION: Final` | 56 |
| `T/catalog/test_export_artifact.py` | `"parrot-catalog@1.6.0"` | 49 |

### Verified imports

```python
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, PARROT_CATALOG_VERSION, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_INSTRUCTIONS, INFOCARD_SCHEMA, InfoCardComponent
from parrot.outputs.a2ui.models import Component, CreateSurface
```

### Existing signatures

- `INFOCARD_SCHEMA` is a JSON-Schema **dict** (`infocard.py:19-52`), not a Pydantic model; `variant` enum
  `["default", "hero", "banner"]` (`:30`).
- `build_guide(enabled: frozenset[str] | None = None) -> str`; `GUIDE_MAX_CHARS = 10_500` (`guide.py:20`).
- `_violates_enum(prop_schema, value)` (`_conformance.py:155`) — generic enum check used for every component prop.
- Export CLI: `python -m parrot.outputs.a2ui.catalog.export --write|--check <abs path>`; guard
  `scripts/a2ui/check_catalog_version.py --base-commit <full sha>` (no bypass flag).

### Does NOT exist

- No `titleStyle`, `titleFont`, `headerStyle` or typography prop on any component.
- No InfoCard-specific validator in `_conformance.py` (InfoCard enums go through the generic check).
- No Pydantic model for InfoCard props.

---

## 7. Implementation Notes & Constraints

- Two tasks: (1) M1 + M3 schema tests that do not need the export (`test_enum_in_schema...` reads the artifact, so it is written
  in task 2); (2) M2 version bump + export + artifact tests + M4 docs, **blocked on navigator-svelte FEAT-1086 M1 merged**.
- Never hand-edit the artifact or the lock.

## 8. Open Questions

- [x] **Q1 — the System A default.** *Decided by the maintainers, 2026-12-05*: `plain` is the default; `editorial` is opt-in for the 14
      editorial dashboards. Evidence: *Speed to Hire* (`12b03cc3`) and *Regions* (`12a89044`), the sources navigator-svelte D9
      cites for the Georgia title, both use `.top-row h1 {26px; 700; letter-spacing -0.01em}`, as do 75 of 89.
- [x] **Q2 — names.** *Decided by the maintainers, 2026-12-05*: `editorial` | `plain`.
- [x] **Q3 — explicit `plain` vs omitted.** *Accepted by the maintainers, 2026-12-06 (draft answer kept)*: omit it. Both mean the same under System A. Should the instructions tell the model to omit the
      prop for plain titles (this draft: yes, to keep surfaces small), or always set it so the intent is visible in the JSON?

## Design Compliance

N/A for fieldsync rules R2/R3/R5 (no endpoint, no `app.py`, no service). R1: reuses the catalog's schema dict, generic enum
conformance, guide and export mechanics; no new helper. R4: no new function beyond a few dict entries and strings. R6: tests use the
real schema, the real exported artifact and `validate_envelope`; no doubles.

## Revision History

- 0.1 (2026-12-05): draft from the troc pilot (fieldsync `rb-run/gaps.md` row 1) and a survey of the legacy 89 exported dashboards.
- 0.2 (2026-12-05): the maintainers' answers — omitted = `plain` under System A (description, instructions, guide say so); names kept;
  renderer sizes/colours recorded as FEAT-1086's.
- 0.3 (2026-12-06): Q3 closed (omit for plain); approved by the maintainers.
