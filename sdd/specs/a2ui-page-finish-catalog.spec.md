---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, system-a, fidelity, infocard, datatable, legacy-dashboards]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.outputs.a2ui.catalog.parrot.infocard, parrot.outputs.a2ui.catalog.parrot.datatable]
---

# Feature Specification: A2UI catalog — page finish (`InfoCard.logo`, `DataTable.pageSize` / `showCount`)

**Feature ID**: FEAT-980 (reserved at `dev` `3dec19970d`, label `a2ui-page-finish-catalog`)
**Date**: 2026-12-06 (rev 0.1)
**Author**: Claude (for the maintainers; input is group 1 "page finish" of the 2026-12-06 A2UI re-audit)
**Status**: approved (the maintainers, 2026-12-06)
**Target version**: `parrot-catalog@1.8.0` (after FEAT-979 ships `1.7.0`; FEAT-979 is approved but not yet implemented —
`titleStyle` is absent at `026b7bc023`)
**Counterparts**:
- **navigator-svelte FEAT-1089** `a2ui-page-finish` renders both props and carries the six renderer-only items of the
  group (stamp, tabs, URL state, brand rule, print, row count). It lands **before** this repo exports `1.8.0` (its M7)
  and re-vendors afterwards. Same sequencing rule as FEAT-977/979: export only after the renderer is merged.
- **report-builder**: automatic once its `TAUGHT_PROPS` lists `InfoCard.logo` and `DataTable.pageSize`/`showCount` and it
  re-vendors `1.8.0` — follow-up line only (§7).

**Anchors.** Every `path:NN` is verified on ai-parrot `origin/dev` `026b7bc023`. `CAT` =
`packages/ai-parrot/src/parrot/outputs/a2ui/catalog`; `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## 1. Motivation & Business Requirements

### Problem Statement

Group 1 of the re-audit (`fieldsync/artifacts/legacy-dashboards-audit/data/_a2ui_reaudit_2026-12-06.json`) lists eight
"page finish" gaps between the legacy hand-built dashboards and A2UI reports. Six are renderer behaviour and need no
catalog change (see FEAT-1089). Two need the agent to say something it cannot say today:

1. **client-logo-header (18 exports, partial).** Eleven of the legacy exports embed the client logo at the left of the page
   header (`.hdr > .hdr-left > img + .sep + eyebrow + h1`, e.g. Directory `425d92a0:194`). `InfoCard` has an `image`
   prop (`CAT/parrot/infocard.py:25`), but the renderer draws it only on default cards, above the title, at 128px tall
   (`InfoCard.svelte:98`). An agent has no way to ask for "the tenant's logo in the hero". An image URL is the wrong
   contract: the agent does not know the tenant's CDN path, and a model-written URL is an injection surface.
2. **row-count (6) + pagination (6), partial.** the legacy long tables show `Showing 300 of 4,812` with **Show more** /
   **Show all** (Speed to Hire: `PAGE = 300`, the page resets on a filter change). `DataTable` has only `totalRows` /
   `truncated` (`CAT/parrot/datatable.py:157`), which describe a **server** cap. Nothing lets the agent ask for a
   client-side page size on a fully loaded table, or ask for a visible row count when nothing is truncated.

### Goals

- G1. `InfoCard.logo`: an enum token, `"tenant"` or `"none"` (default when absent: none). Honoured on `variant: "hero"`
  only. The renderer resolves the actual image from the tenant's branding; the agent never supplies a URL.
- G2. `DataTable.pageSize`: an integer from 10 to 1000. When set, the renderer shows the first `pageSize` rows with
  **Show more** (+`pageSize`) and **Show all**, and resets to the first page whenever the filtered row set changes.
- G3. `DataTable.showCount`: a boolean, default `false`. When `true`, the renderer always shows `Showing N of M`,
  where N is the rows on screen and M is the filtered total. With `pageSize` set, the count is always on.
- G4. Bump `PARROT_CATALOG_VERSION` to `1.8.0`, extend the guide and `DESCRIPTION` text, and keep the export artifact
  test green.

### Non-Goals

- No `Tabs` change. `Tabs` is in the **basic** catalog (`CAT/basic/layout.py:94`), which mirrors the standard A2UI basic
  set. Sticky behaviour and deep links are renderer behaviour (FEAT-1089).
- No refresh/stamp prop. `InfoCard.asOf` already exists (`infocard.py:41`). The always-visible stamp is a renderer fix.
- No URL-state, print or brand-colour prop: all three are renderer or host concerns.
- No server-side paging change. `A2uiPagedGrid` (linked, `GRID_PAGE_SIZE = 20`) stays as is.

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | `logo` is an enum (`tenant`/`none`), not a URL | Agents don't know CDN paths; this removes a URL-injection surface; the image source belongs to the host (tenant branding) |
| D2 | `logo` is honoured only on `hero` | The re-audit gap is the page header. A logo on a banner or card has no reference in the legacy exports |
| D3 | `pageSize` range 10..1000 | the legacy-report author uses 300; below 10 is pointless; above 1000 the table should be server-paged |
| D4 | `pageSize` is ignored when `truncated`/`totalRows` is set | Those mean a server cap, and mixing the two counts is ambiguous. The guide says so |
| D5 | `showCount` defaults to `false` | No change for existing reports; the legacy-report author shows the count on long tables only |
| D6 | No `"program"` token: `logo` is `tenant` or `none` (Q1, the maintainers 2026-12-06) | `logo: "tenant"` **does show a logo**: the renderer resolves it to the same image `ProgramLogo` shows in the app header today (the per-program CDN branding file `clients/<slug>/branding/sidebar.png`, then the legacy host). So the hero shows the program's logo; there is just no second token for it |
| D7 | No default `pageSize` (Q2, the maintainers 2026-12-06) | Paging is explicit; a silent default would change existing reports, and the renderer already virtualises long grids |

## 3. Module Breakdown

| Module | Files | Work |
|---|---|---|
| M1 InfoCard.logo | `CAT/parrot/infocard.py` | Add `"logo": {"type": "string", "enum": ["tenant", "none"], "description": ...}` after `asOfLabel`; extend `DESCRIPTION` with one sentence |
| M2 DataTable paging | `CAT/parrot/datatable.py` | Add `pageSize` (integer, 10..1000) and `showCount` (boolean) beside the `style` hand-added prop (FEAT-527 pattern, not derived); extend `DESCRIPTION` |
| M3 Version + guide | `CAT/base.py:56`, guide text | `1.8.0`; guide entries for both props |
| M4 Tests | `T/test_components_card_kpicard_timeline_form.py`, `T/test_components_chart_datatable_map.py`, `T/catalog/test_export_artifact.py`, `T/catalog/test_guide.py` | Schema accepts and rejects the right values; version pin |

## 4. Test Specification

- InfoCard: `logo: "tenant"` validates; `logo: "https://…"` fails validation; absent stays valid.
- DataTable: `pageSize: 300` validates; `9`, `1001` and `"300"` fail; `showCount: true` validates.
- `PARROT_CATALOG_VERSION == "1.8.0"`; the exported artifact carries both props.
- The guide mentions `logo`, `pageSize` and `showCount` (pinned by `test_guide.py`).

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide_page_finish.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
markers: none

### Validation Commands

```bash
source .venv/bin/activate
pytest packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py \
       packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py \
       packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py \
       packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q
ruff check packages/ai-parrot/src/parrot/outputs/a2ui/catalog
```

## 5. Acceptance Criteria

- AC1 `InfoCard` schema has `logo` with the enum `["tenant", "none"]`, and a URL value is rejected.
- AC2 `DataTable` schema has `pageSize` (int, 10..1000) and `showCount` (bool).
- AC3 `PARROT_CATALOG_VERSION == "1.8.0"`. This lands after FEAT-979 `1.7.0` and after FEAT-1089 M1–M6 merge in svelte.
- AC4 The guide/`DESCRIPTION` text teaches both props, including D2 and D4.

## 6. Codebase Contract (verified on `origin/dev` `026b7bc023`)

### Edit Sites (`grep -c` = 1 for every anchor)

| File | Anchor | Line |
|---|---|---|
| `CAT/parrot/infocard.py` | `"asOfLabel": {` | 45 |
| `CAT/parrot/infocard.py` | `"required": ["title"],` | 51 |
| `CAT/parrot/datatable.py` | `DATATABLE_SCHEMA["properties"]["style"] = {` | 45 |
| `CAT/parrot/datatable.py` | ``Set `totalRows`/`truncated` when the row set is capped.`` | 157 |
| `CAT/base.py` | `PARROT_CATALOG_VERSION: Final[str] = "1.6.0"` | 56 (FEAT-979 moves it to 1.7.0 first) |

### Existing signatures

- `InfoCard` properties: `title, subtitle, body, image, badge, footer, variant (default|hero|banner), eyebrow, asOf,
  asOfLabel` (`infocard.py:20-51`); `@register_component("InfoCard")` at `:65`.
- `DATATABLE_SCHEMA = derive_schema(StructuredTableConfig, binding_fields=("data",), required=("columns",))`
  (`datatable.py:32`); hand-added `style` enum at `:45` (FEAT-527); `class DataTableComponent` at `:183`.
- `Tabs(tabs: list[TabItem], min_length=1)`, `TabItem(title: DynamicString, child: str)` (`basic/layout.py:85-104`).
  This spec does not touch them.

### Does NOT exist (grep over `CAT` returned nothing)

- `pageSize`, `showMore`, `showCount`, `"logo"` in any catalog component.
- `InfoCard.titleStyle` (FEAT-979, approved but not implemented yet).

## 7. Implementation Notes & Constraints

- Hand-add the DataTable props the same way as `style` (FEAT-527): `StructuredTableConfig` is the frontend-agnostic
  renderer contract and stays clean.
- **report-builder follow-up (not designed here):** add `InfoCard.logo` and `DataTable.pageSize`/`showCount` to
  `TAUGHT_PROPS`, and re-vendor `1.8.0`. Its freshness stamp already works: `reportbuilder/a2ui.py` emits `snapshot_at`
  per source (`_qs_descriptor :352`, `_host_descriptor :376-383`, `linked/bake.py:198`), so FEAT-1089 needs nothing
  more from it.

## 8. Open Questions

- [x] Q1 Should `logo` also accept `"program"` (the program logo rather than the client logo), for tenants with several
  programs? **Recommendation: no, not now.** the legacy 11 exports all show the client logo, and `tenant` resolves to
  whatever `ProgramLogo` shows today (per-program CDN branding). — **Accepted by the maintainers, 2026-12-06** (D6). To be explicit,
  because "no" here is easy to misread: **the logo IS shown.** `logo: "tenant"` on the hero renders the program's CDN
  branding logo (the one in the app header). Q1 only declines a *second* token, `"program"`.
- [x] Q2 Should `pageSize` have a default (e.g. 300) when the table has more than 500 rows? **Recommendation: no.** Keep it
  explicit; the renderer already virtualises long grids, and a silent default changes existing reports. — **Accepted by
  the maintainers, 2026-12-06** (D7): no default `pageSize`.

## Design Compliance

- [x] R1 Library-first: reuses the existing `derive_schema` and the FEAT-527 hand-added prop pattern. No new helper.
- [x] R1 Repo reuse: grep over `CAT` for pageSize/showMore/showCount/logo came back empty; `asOf` is reused, not duplicated.
- [x] R2 Endpoints: N/A (schema only).
- [x] R2 Plain-handler module touched: N/A.
- [x] R3 app.py: N/A.
- [x] R4 Complexity: dict literals only; no function grows.
- [x] R5 Layering: catalog (contract) only; rendering lives in FEAT-1089.
- [x] R6 Test doubles: N/A (pure schema tests; no request/session doubles).

## Revision History

- rev 0.1 (2026-12-06): draft from the re-audit's group 1.
- rev 0.2 (2026-12-06): **approved by the maintainers.** Q1 and Q2 accepted as recommended (D6, D7); D6 states explicitly that
  `logo: "tenant"` shows the program's CDN logo. Added the §4 Validation Contract. FEAT-979 (`1.7.0`) is merged, so the
  §6 line numbers moved (re-verified at task time). The `1.8.0` bump/export (M3 version half) is held as blocked-external
  tonight: catalog version sequencing is decided by the maintainers after the parallel build. The new test files replace the
  edits to the shared test modules named in M4, to keep parallel features out of each other's files.
