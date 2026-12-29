---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, photo-gallery, lightbox, fidelity, legacy-dashboards]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.outputs.a2ui.catalog.parrot.photogallery]
---

# Feature Specification: A2UI catalog — `PhotoGallery` component (grid, lazy loading, zoomable lightbox)

**Feature ID**: FEAT-981 (reserved at `dev` `8af215581c`, label `a2ui-photo-gallery`)
**Date**: 2026-12-06 (rev 0.2)
**Author**: Claude (for the maintainers — group 7 "photos" of the 2026-12-06 A2UI re-audit)
**Status**: approved (the maintainers, 2026-12-06)
**Target version**: next minor `parrot-catalog` at implementation time (do NOT pin a number here; `1.6.0` is current at
`CAT/base.py:56`, `1.7.0` is already claimed by FEAT-979)
**Counterparts**:
- **navigator-svelte FEAT-1092** `a2ui-photo-gallery` renders the component (grid, lazy loader, zoomable Lightbox). Sequencing
  rule as FEAT-977/979: the renderer merges first; this repo exports the new catalog version only after it.
- **report-builder**: follow-up line only (teach `PhotoGallery` in `TAUGHT_PROPS` and bind a photo dataset) — not designed here.

**Anchors.** Every `path:NN` is verified on ai-parrot `origin/dev` `026b7bc023` (the reservation commit `8af215581c` touches only
the id ledger). `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`; `T` = `packages/ai-parrot/tests/outputs/a2ui`;
`EXP` = fieldsync `artifacts/legacy-dashboards-audit/export-for-legacy-reports`.

---

## 1. Motivation & Business Requirements

The 2026-12-06 re-audit (fieldsync `artifacts/legacy-dashboards-audit/data/_a2ui_reaudit_2026-12-06.json`) left two photo
features with status `missing`, each used by **3** of the legacy exported dashboards:

| Feature | What the dashboards do | What A2UI has today |
|---|---|---|
| `photo-gallery` | A grid of photos from a dataset, paginated / "show more", lazily loaded | Nothing. Only the basic `Image` (a single `url`) |
| `image-lightbox` | Click a photo → full-screen viewer with prev/next, zoom and pan, details | Nothing. Basic `Image` is a plain `<img>` |

Evidence in the exports:

- `EXP/epson__epson-compliance-photo-gallery__94075d2c.html` (536 lines): querysource slug
  `epson_compliance_products_planogram_html` (:270); rows grouped by `photo_id`/url with a compliance analysis and score
  (:301-315); filters (:358-366); pagination (:393); grid `<img loading="lazy">` (:437); modal with prev/next (:250-251), an
  "Open full size" zoom (:259), chips, a slots card and a markdown analysis pane (:245-264); keyboard open (:455).
- a legacy marketing-360 photo report (975 lines): a photos slug (:363), one row
  per photo (`photo_url` or `blob_ref`, plus section/field/question/submission, :705-706); a per-visit "story" with chapters by
  section (`openStory`, ~:756-776, `data-src` at :769); a **sequential loader**, 2 at a time, with "Waiting…/Loading…" placeholders
  and an error state (`loadQueue`/`stopQueue`, :827-836); a lightbox (`lbx-img`, :351) with wheel + pinch **zoom up to 8×** and
  pan (`Z {s,x,y}`, `ZMAX=8`, `zTo`/`zClamp`/`zReset`, ~:779-790).
- `EXP/other__example-field-execution-report__53d4f0e6.html` (1829 lines): photo url sniffed from
  `PHOTO_URL_KEYS = ['picture_url','image_url','photo_url','photo','picture','image','url','file_url']` (:1678); grouped by
  store + date; first 8 shown with `loading="lazy"` and an `onerror` fallback (:1715); modal image (:1268).

Common denominator: **rows in → a captioned, lazily loaded grid → a lightbox with navigation, zoom/pan and a detail pane.**

### Goals
- G1. A new parrot catalog component `PhotoGallery` bound to dataset rows (`data`), so an agent can emit a photo gallery the way it
  emits a `DataTable`.
- G2. Declarative lazy loading: `"viewport"` (native `loading="lazy"`) or `"sequential"` (bounded concurrency, a client style).
- G3. Lightbox behaviour is part of the contract (`lightbox`, `zoom`), rendered by the svelte counterpart.
- G4. A deterministic Basic Catalog lowering fallback (a `Column` of `Image` + caption rows) for hosts without the renderer.

### Non-Goals
- Extending the basic `Image` (see §4 D1 — it is pinned to the vendored official catalog).
- Fetching / signing photo URLs in the catalog. v1 supports **absolute `http(s)` urls only** (Q1, decided): the renderer passes
  them through; relative paths and `blob_ref` values render as the error tile. Proxy resolution is a follow-up.
- The a client per-visit "story" chapter layout as a distinct mode (Q2, decided: phase 2; v1 approximates it with `groupField`).
- Filters inside the component (the existing `FilterBar` + cross-filter already scope rows).

---

## 2. Design

### 2.1 Component contract

```jsonc
{
  "component": "PhotoGallery",
  "title": "Planogram compliance photos",          // optional
  "data": {"path": "/datasets/photos"},             // row binding, same convention as DataTable
  "urlField": "photo_url",                          // required: column holding the image url
  "captionField": "store_name",                     // optional: caption under the thumbnail
  "subtitleField": "visit_date",                    // optional: second caption line
  "groupField": "store_name",                       // optional: section headers, input order kept
  "detailFields": [                                 // optional: label/value pairs in the lightbox pane
    {"field": "score", "label": "Score", "format": "percent"}
  ],
  "analysisField": "compliance_analysis",           // optional: markdown shown in the lightbox pane (sanitised)
  "pageSize": 24,                                   // optional, default 24; "Show more" appends a page
  "lazy": "viewport",                               // "viewport" (default) | "sequential"
  "concurrency": 2,                                 // only with lazy="sequential"; 1..6, default 2
  "thumbAspect": "4:3",                             // "1:1" | "4:3" (default) | "3:4" | "16:9"
  "lightbox": true,                                 // default true
  "zoom": true                                      // default true; wheel/pinch zoom (max 8x) + pan inside the lightbox
}
```

- `data` uses the DataTable convention (`CAT/parrot/datatable.py:32-34`, `derive_schema(..., binding_fields=("data",))`).
- Rows whose `urlField` value is empty/non-string are skipped (counted, not rendered) — never an `<img src="">`.
- Display-only (`requires_actions=False`); no new reaction or event in v1 and **no feature gate** (Q4, decided).
- `urlField` values are documented as absolute `http(s)` urls (Q1, decided); the catalog does not validate the url shape
  (a binding is never checked), the renderer refuses anything else.

### 2.2 Lowering (Basic Catalog fallback)

`Column` → optional title `Text` (`parrot_role: "title"`) → for the first `pageSize` rows a `Column` of `Image`
(`url`, `description` = caption, `fit: "cover"`, `variant: "mediumFeature"`) + caption `Text`, each tagged
`metadata.extensions.parrot_role = "photo"`. Input order is preserved (Timeline rule, `CAT/parrot/timeline.py:1-6`). The lowering
reads rows from `data_model` at the bound path; an unresolvable path lowers to the title only plus a `parrot_role:
"empty"` Text.

### 2.3 INSTRUCTIONS (draft)

> Use PhotoGallery to show photos from a dataset: bind `data` to the rows and name the url column in `urlField`. Add
> `captionField`/`subtitleField` for labels, `groupField` for section headers, `detailFields` and `analysisField` (markdown) for
> what the lightbox shows next to the enlarged photo. Use `lazy: "sequential"` for large photo sets (loads a few at a time);
> otherwise leave the default. Never put image urls in a DataTable column when the user wants to see the photos.

---

## 3. Modules

| # | Module | Files |
|---|---|---|
| M1 | Component: schema, INSTRUCTIONS, `lower` | `CAT/parrot/photogallery.py` (new) |
| M2 | Registration + guide example + conformance | `CAT/parrot/__init__.py`, `CAT/parrot/guide_examples.py`, conformance tests |
| M3 | Catalog version bump + export/lock | `CAT/base.py:56`, regenerated export (`CAT/export.py:349,376`) — **only after FEAT-1092 merges** |
| M4 | Tests | `T/catalog/test_photogallery.py` (new), `T/test_catalog_model.py` parametrize lists |

---

## 4. Decisions

- **D1. New parrot component, not `Image` props.** `CAT/basic/media.py:101` `class Image(Component)` mirrors the vendored official
  basic `catalog.json` and is pinned by the anti-drift test `T/catalog/test_basic_primitives.py`. Adding props there would fork the official
  catalog. A parrot-namespace component is the established route (Timeline, InfoCard, KPICard).
- **D2. Row binding, not an inline `photos` array.** All three dashboards read photos from a querysource slug; binding `data` makes
  the gallery follow FilterBar / cross-filter scoping for free, like DataTable.
- **D3. Field names, not sniffing.** The field-execution export sniffs 8 url keys (:1678); the catalog requires an explicit
  `urlField` (deterministic, conformance-checkable). The agent knows the columns.
- **D4. Lazy modes are renderer hints.** The catalog only declares `lazy`/`concurrency`; the renderer owns the loader.
- **D5. Markdown analysis is sanitised by the renderer** (DOMPurify there); the catalog passes the raw string.
- **D6. Absolute urls only in v1** (Q1). No proxy / `blob_ref` resolution, no presigning; the svelte download button appears
  only for absolute urls.
- **D7. No feature gate** (Q4): `PhotoGallery` is display-only and joins the catalog ungated; it is not added to
  `_interactions.ENABLED_FEATURES` or any gate table.
- **D8. Generic detail pane** (Q6): `analysisField` (markdown) + `detailFields`; no the client-specific slots card.
- **D9. a client story layout is phase 2** (Q2); report-builder teaching is a follow-up (Q5); the zoomable viewer is the existing
  svelte `Lightbox` with an opt-in `zoomable` prop (Q3).
- **D10. Version sequencing (the maintainers, 2026-12-06).** M1/M2/M4 are built on the working catalog source without a version bump; M3
  (bump + export + lock) is decided by the maintainers after the parallel build of the group-7 family, and waits for navigator-svelte
  FEAT-1092. Until M3 lands, `test_export_artifact.py::test_committed_artifact_is_fresh` is expected red on the feature branch.
- **D11. Guide budget.** `GUIDE_MAX_CHARS` (10 500) is never raised; the PhotoGallery guide line must fit by trimming existing
  wording (all-gates guide was 10 475 chars at `0d736659c6`).

---

## 5. Codebase Contract

### Verified imports (as used by `CAT/parrot/timeline.py:8-14`)
```python
from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.models import Component
from parrot.outputs.a2ui.catalog.parrot._derive import derive_schema   # CAT/parrot/datatable.py:24
```

### Existing signatures
- `@register_component("Timeline")` on `class TimelineComponent` with `SCHEMA`, `INSTRUCTIONS`,
  `def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree` — `CAT/parrot/timeline.py:43-50`.
- `DATATABLE_SCHEMA = derive_schema(..., binding_fields=("data",), ...)` — `CAT/parrot/datatable.py:32-34`.
- `PARROT_CATALOG_VERSION: Final[str] = "1.6.0"` — `CAT/base.py:56`.
- `ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})` —
  `CAT/parrot/_interactions.py:39`.
- Component import list in `CAT/parrot/__init__.py:13-26` (alphabetical; `timeline` last before `_interactions`).

### Edit sites (`grep -c` on `026b7bc023`)
| File | Anchor | Count |
|---|---|---|
| `CAT/parrot/__init__.py` | `    timeline,  # noqa: F401` | 1 |
| `CAT/base.py` | `PARROT_CATALOG_VERSION: Final[str] = "1.6.0"` | 1 |
| `T/test_catalog_model.py` | `@pytest.mark.parametrize("name", ["KPICard", "InfoCard", "Timeline"])` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/inline/prompt.py` (NOT edited — see Does NOT Exist) | `INLINE_COMPONENTS` | 2 |

### Does NOT exist (do not reference)
- No `PhotoGallery`, `Gallery`, `Lightbox` or `photogallery` module in `CAT/parrot/` (`ls` on `026b7bc023`).
- No `zoom`, `lightbox`, `lazy` or `data` prop on basic `Image` (`CAT/basic/media.py:101`), and none may be added (D1).
- No photo-url resolution helper in the catalog; no presigning in `parrot.outputs.a2ui`.
- `PhotoGallery` is NOT an inline component: `INLINE_COMPONENTS` (`a2ui/inline/prompt.py:29`) stays
  `{"KPICard", "InfoCard", "Timeline", "Graph"}` — a dataset-bound gallery does not fit the inline lane.

---

## 6. Acceptance Criteria

- AC1. `PhotoGallery` is registered, appears in the exported catalog with the schema in §2.1, and `urlField` + `data` are required.
- AC2. Conformance rejects unknown props on `PhotoGallery` (same path as `T/catalog/test_conformance_props.py:55`).
- AC3. `lower` emits title + one `Image`/caption group per row up to `pageSize`, in input order, skipping rows without a url.
- AC4. `lazy` accepts only `viewport|sequential`; `concurrency` is bounded 1..6 and ignored for `viewport`.
- AC5. The guide/INSTRUCTIONS mention `PhotoGallery` once with a compact example; `INLINE_COMPONENTS` unchanged.
- AC6. Version bump to the next minor happens in M3 only, after navigator-svelte FEAT-1092 is merged and the maintainers sequences the
  catalog versions of the parallel group (D10).
- AC7. `GUIDE_MAX_CHARS` is unchanged; `build_guide()` stays within it in every phase including the union of all example gates.

## 7. Test Specification
- `T/catalog/test_photogallery.py`: schema required fields; lowering order; skipped-url rows; unresolvable binding → empty;
  `pageSize` truncation; enum/bounds validation. Mutation check: drop the url-skip branch → AC3 test goes RED.
- Extend `T/test_catalog_model.py:111` parametrize with `"PhotoGallery"`.

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_model.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py
markers: none

## 7a. Design Compliance (ARCHITECTURE.md)
- [x] R1 Library-first: the catalog machinery (`register_component`, `derive_schema`, `BasicNode`) is reused; no new helper.
  Findings: `CAT/parrot/timeline.py`, `CAT/parrot/datatable.py`.
- [x] R1 Repo reuse: no gallery/lightbox component exists in the catalog (`ls CAT/parrot/`); svelte side reuses
  `Lightbox.svelte` (FEAT-1092).
- [x] R2 Endpoints: N/A (no HTTP surface).
- [x] R2 Plain-handler migration: N/A.
- [x] R3 app.py: N/A (library).
- [ ] R4 Complexity: `lower` ≤ 60 lines / CC ≤ 10 — verified with `ruff`/`flake8` at implementation.
- [x] R5 Layering: catalog declares, renderer renders, host resolves urls.
- [x] R6 Test doubles: N/A (pure functions over dicts); mutation check listed in §7.

---

## 8. Open Questions (all resolved — the maintainers, 2026-12-06)

- [x] **Q1. Photo URL auth.** the client/a client slugs return `photo_url` (S3 or proxy) and sometimes a `blob_ref`; fieldsync photos
  need an authenticated blob fetch. *Recommendation:* the catalog takes a plain url; the svelte renderer passes through absolute
  `http(s)` urls and routes relative / `blob_ref` values through the existing authenticated proxy. No presigning in the catalog.
  **Decision**: Accepted by the maintainers, 2026-12-06, with the group decision **absolute urls only in v1** (stricter than the recommendation: relative / `blob_ref` values are NOT proxied in v1; follow-up). → D6.
- [x] **Q2. a client per-visit "story" (chapters by section).** *Recommendation:* phase 2; v1 covers it partially with `groupField`
  (section headers). Add a `layout: "story"` later only if the legacy-report author asks.
  **Decision**: Accepted by the maintainers, 2026-12-06: phase 2. → D9.
- [x] **Q3. Shared zoomable viewer.** *Recommendation:* add zoom/pan to the existing svelte `Lightbox.svelte` behind an opt-in prop
  so the fieldsync gallery can adopt it later; no separate viewer component.
  **Decision**: Accepted by the maintainers, 2026-12-06: extend the existing `Lightbox` with `zoomable`. → D9.
- [x] **Q4. Feature gate.** *Recommendation:* no gate — display-only, no new reactions; gating is for interaction vocabulary
  (`_interactions.ENABLED_FEATURES`). A `photoClick` event can come later behind a gate.
  **Decision**: Accepted by the maintainers, 2026-12-06: no gate. → D7.
- [x] **Q5. Report-builder binding/teaching.** *Recommendation:* follow-up line in RB (TAUGHT_PROPS + a photo dataset example)
  after the catalog version ships.
  **Decision**: Accepted by the maintainers, 2026-12-06: report-builder teaching is a follow-up. → D9.
- [x] **Q6. the client AI analysis pane.** *Recommendation:* generic `analysisField` (markdown) + `detailFields`; no the client-specific
  slots card in v1.
  **Decision**: Accepted by the maintainers, 2026-12-06: generic analysis panel. → D8.

## Revision history
- rev 0.1 (2026-12-06): draft from the group-7 re-audit.
- rev 0.2 (2026-12-06): approved by the maintainers. Q1-Q6 accepted (Q1 narrowed to absolute urls only); decisions D6-D11 added
  (no gate, generic pane, phase-2 story, version sequencing after the parallel build, guide budget); Validation Contract added.
