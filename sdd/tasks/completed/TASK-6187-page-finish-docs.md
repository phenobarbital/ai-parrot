# TASK-6187: Documentation — `wiki/outputs/a2ui-system-a-and-interactions.md` (page finish props)

**Feature**: FEAT-980 — A2UI catalog: page finish (`InfoCard.logo`, `DataTable.pageSize` / `showCount`)
**Spec**: `sdd/specs/a2ui-page-finish-catalog.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 1h)
**Depends-on**: TASK-6184, TASK-6185, TASK-6186
**Assigned-to**: unassigned

---

## Context

The spec's `docs.policy` is `required` with page `wiki/outputs/a2ui-system-a-and-interactions.md` and api modules
`parrot.outputs.a2ui.catalog.parrot.infocard`, `parrot.outputs.a2ui.catalog.parrot.datatable`. This task documents the
two new contracts next to the existing "Hero title style" section (FEAT-979 style).

Do not write a catalog version number for these props (write "catalog next" or no version): the `1.8.0` export is
TASK-6188, blocked-external on the maintainers' version sequencing; that task fixes the version wording when it runs.

---

## Scope

- Add `### Hero logo (`logo`)` after the `### Hero title style (`titleStyle`)` section: the enum, hero-only (D2), the
  renderer resolving `tenant` to the program's CDN branding logo — **the logo is shown** (D6) — and "never a URL" (D1);
  one JSON example.
- Add `### Client-side paging and row count (`pageSize`, `showCount`)`: range 10..1000 (D3), no default (D7), D4
  (ignored with `truncated`/`totalRows`), D5; the renderer behaviour (Show more / Show all, reset on filter change,
  `Showing N of M`); one JSON example.
- Keep the page within the `sdd/templates/techwiki-page.md` shape (frontmatter untouched).

**NOT in scope**: code, the version line, other wiki pages.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `dev` `0edccf7c99`.

### Existing anchors

- `### Hero title style (`titleStyle`)` at :256 (count 1); the section ends before `### Map bubbles (`sizeField`, `colorField`)` at :267 (count 1).
- Section style to copy: `### Section banner` (:247-254) and `### Hero title style` (:256-265): one paragraph + one fenced JSON line.

### Does NOT Exist

- No `logo`, `pageSize` or `showCount` mention anywhere under `wiki/`.

---

## Complexity Contract

N/A (docs).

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

- The props must exist (TASK-6184/6185) and the guide text be final (TASK-6186) so the page quotes the shipped wording.
- Parallel features tonight may also add sections to this page; keep the additions as two self-contained sections
  inserted at the anchor above.

---

## Implementation Blueprint

### Steps (in order)

1. Read the final `logo`, `pageSize`, `showCount` descriptions from the code (after TASK-6184/6185 merged).
2. Insert the two sections between `### Hero title style` and `### Map bubbles`.
3. Run the techwiki check.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)

```markdown
<!-- AFTER the Hero title style section, i.e. just above `### Map bubbles (`sizeField`, `colorField`)`
     occurrences: 1 (verified: grep -cF '### Map bubbles (`sizeField`, `colorField`)' → line 267) -->
### Hero logo (`logo`)

`InfoCard.logo` is `"tenant"` or `"none"` (omitted = none) and applies to `variant: "hero"` only. `"tenant"` shows the
program's logo — the same image as the app header (`clients/<slug>/branding/sidebar.png` on the CDN, then the legacy
host) — at the left of the title, with a thin separator. The agent never supplies a URL; an invalid value (a URL
included) is dropped with `INVALID_PROP_VALUE`. The renderer is navigator-svelte FEAT-1089 M4; a share link hides the
logo until report-builder carries the program in the share payload.

```json
{"id": "hero", "component": "InfoCard", "variant": "hero", "title": "Directory", "logo": "tenant"}
```

### Client-side paging and row count (`pageSize`, `showCount`)

<!-- FILL IN: one paragraph — pageSize 10..1000, no default; Show more (+pageSize) / Show all; the page resets when the
     filtered rows change; showCount (default false) always shows "Showing N of M" (N on screen, M after filters), and is
     implied by pageSize; both ignored on a server-capped table (`truncated`/`totalRows`) — bounded by D3, D4, D5, D7. -->

```json
{"id": "hires", "component": "DataTable", "columns": [{"name": "name"}], "data": {"path": "/hires"}, "pageSize": 300}
```
```

### FILL IN checklist

- [ ] The paging paragraph.
- [ ] `parrot sdd techwiki check` output in the Completion Note.

---

## Acceptance Criteria

- [ ] Both sections exist with the D1–D7 facts above; the logo section says the logo is shown.
- [ ] `parrot sdd techwiki check --spec sdd/specs/a2ui-page-finish-catalog.spec.md --root .` passes.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/a2ui-page-finish-catalog.spec.md --root .`

---

## Test Specification

N/A (docs; validated by the techwiki check).

---

## Agent Instructions

Edit only the wiki page. Commit as `docs(a2ui-page-finish-catalog): TASK-6187 — page finish props`.

---

## Completion Note

Done. Two sections added before 'Map bubbles'; no version number written. `parrot sdd techwiki check`: 'Docs: required — ok'.
