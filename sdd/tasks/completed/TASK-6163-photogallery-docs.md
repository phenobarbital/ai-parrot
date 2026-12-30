# TASK-6163: Documentation — `PhotoGallery` in `wiki/outputs/a2ui-system-a-and-interactions.md`

**Feature**: FEAT-981 — A2UI catalog `PhotoGallery` component (grid, lazy loading, zoomable lightbox)
**Spec**: `sdd/specs/a2ui-photo-gallery.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6161, TASK-6162
**Assigned-to**: unassigned

---

## Context

The spec's frontmatter sets `docs.policy: required`, pages `[wiki/outputs/a2ui-system-a-and-interactions.md]`, api_modules
`[parrot.outputs.a2ui.catalog.parrot.photogallery]` (FEAT-801 documentation task). It documents the symbols TASK-6161 creates
and the guide line / fixture example TASK-6162 adds, so it runs last.

---

## Scope

- Add a `### Photo gallery (\`PhotoGallery\`)` subsection after `### Map bubbles (\`sizeField\`, \`colorField\`)` and before
  `### Indicator format and grouped \`rowClick\``. Content: purpose (3 the legacy-report author dashboards: the client compliance gallery, a client
  marketing 360, field execution report); the props table from spec §2.1; absolute `http(s)` urls only in v1 (D6, proxy is a
  follow-up); lazy `viewport` vs `sequential` + `concurrency` (renderer hints, D4); lightbox + `zoom` rendered by
  navigator-svelte FEAT-1092 (existing `Lightbox` with `zoomable`); Basic Catalog lowering (`Column` of `Image` + caption,
  `parrot_role: "photo"`, url-less rows skipped, `parrot_role: "empty"` when the binding does not resolve); ungated, display-only
  (D7); in `STRIP_COMPONENTS`; the `photo_gallery` fixture-only example; one fenced JSON line.
- Add one line to `### Fixture-only examples` naming `photo_gallery`.
- Do NOT write a catalog version ("since 1.x") — the version is assigned by TASK-6164 (blocked-external).
- Use `sdd/templates/techwiki-page.md` conventions for any new heading/frontmatter (the page already exists; do not rewrite it).

**NOT in scope**: any source or test change; the version number; report-builder teaching (follow-up, spec Q5).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | New `PhotoGallery` subsection + fixture-only line |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

None (docs only).

### Existing Signatures to Use

- Page headings (verified `0d736659c6`): `### Map bubbles (\`sizeField\`, \`colorField\`)` at :267, `### Indicator format and
  grouped \`rowClick\` (\`grouped-interactions\`, closed)` at :279, `### Fixture-only examples` at :296.
- `### Section banner` (:247) is the style to copy: one paragraph + a fenced JSON line.
- After TASK-6161: `PHOTOGALLERY_SCHEMA`, `PHOTOGALLERY_INSTRUCTIONS`, `PhotoGalleryComponent` in
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/photogallery.py` — read the merged file; document what is there.

### Does NOT Exist

- ~~a catalog version containing `PhotoGallery`~~ — not yet (TASK-6164).
- ~~proxy / `blob_ref` url resolution~~ — v1 is absolute urls only.
- ~~a `photoClick` event or a `photo-gallery` feature gate~~.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Parallel features tonight (FEAT-980/982/983/984) also add subsections to this page: insert yours as one self-contained block
  at the anchor below; the maintainers resolves ordering conflicts tomorrow.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged `photogallery.py` and the TASK-6162 guide line — *why*: document the code, not the spec draft.
2. Insert the subsection — *why*: FEAT-801 docs policy.
3. Run `parrot sdd techwiki check`.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '^### Indicator format and grouped' wiki/outputs/a2ui-system-a-and-interactions.md) -->
<!-- BEFORE — insert above `### Indicator format and grouped \`rowClick\` ...` (verified: :279) -->
### Photo gallery (`PhotoGallery`)

<!-- FILL IN: one paragraph + props table + lowering paragraph + absolute-url note — bounded by the Scope list above -->

```json
{"id":"g","component":"PhotoGallery","data":{"path":"/photos"},"urlField":"photo_url","captionField":"store","lazy":"sequential"}
```
```

### FILL IN checklist
- [ ] Subsection prose from the merged code.
- [ ] `### Fixture-only examples` line for `photo_gallery`.

---

## Acceptance Criteria

- [ ] The page documents `PhotoGallery` (props, lowering, absolute urls only, ungated, renderer counterpart).
- [ ] No catalog version number is claimed.
- [ ] `parrot sdd techwiki check --spec sdd/specs/a2ui-photo-gallery.spec.md --root .` passes.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/a2ui-photo-gallery.spec.md --root .`

---

## Test Specification

None (docs).

---

## Agent Instructions

Standard SDD flow; close with `parrot sdd task close TASK-6163 a2ui-photo-gallery verified`.

---

## Completion Note

Docs subsection + fixture-only line added; techwiki check: 'Docs: required — ok'. No catalog version claimed.
