# TASK-6159: Documentation — hero title style on the System A wiki page

**Feature**: FEAT-979 — A2UI catalog: per-dashboard hero title style (`InfoCard.titleStyle`)
**Spec**: `sdd/specs/a2ui-hero-title-style.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6158
**Assigned-to**: unassigned

---

## Context

Spec M4 and the `docs.policy: required` page (`wiki/outputs/a2ui-system-a-and-interactions.md`). Documents the prop TASK-6158
creates. It can run before the export (TASK-6160), so it must not claim a catalog version: the prop is described, the version
line is added by TASK-6160 when `1.7.0` is actually exported.

---

## Scope

- Add a `### Hero title style (\`titleStyle\`)` subsection right after `### Section banner` (before `### Map bubbles`).
- Content: the prop, the two values, what each looks like, omitted = `plain` under System A, only meaningful on `variant: "hero"`,
  the survey counts (14 editorial / 75 plain of 89), invalid values dropped with `INVALID_PROP_VALUE`, renderer = navigator-svelte
  FEAT-1086, a one-line JSON example with `"titleStyle": "editorial"`.

**NOT in scope**: any source or test change; any version number for the prop.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

None (docs only).

### Existing Signatures to Use

- After TASK-6158: `INFOCARD_SCHEMA["properties"]["titleStyle"]` = enum `["editorial","plain"]`, description
  "Hero title face. plain = …; editorial = …. Omitted = plain under System A."
- The page's `### Section banner` block (lines 247-254 on `dev` `c13c2a6a6f`) is the style to copy: one paragraph + a fenced JSON line.

### Does NOT Exist

- No catalog version that contains `titleStyle` yet (1.7.0 is TASK-6160). Do not write "since 1.7.0".
- No `serif`/`sans` values; the names are `editorial`/`plain`.

---

## Complexity Contract

N/A (docs).

---

## Implementation Notes

The page has a `### Fixture-only examples` list; do not add an example there (no guide example is created by this feature).

---

## Implementation Blueprint

### Steps (in order)

1. Insert the subsection above `### Map bubbles` — because the 1.5.0 the legacy-report author-fidelity props are grouped there and banner/hero are siblings.
2. Run the validation command.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)

```markdown
<!-- BEFORE — insert above `### Map bubbles (`sizeField`, `colorField`)`
     occurrences: 1 (verified: grep -cF '### Map bubbles (`sizeField`, `colorField`)' → 1) -->
### Hero title style (`titleStyle`)

`InfoCard.titleStyle` picks the hero title face: `plain` (the page's sans heading, upright, no underline) or `editorial`
(serif, italic, bold, underlined). Omitted means `plain` under System A, so producers set it only for an editorial source.
FILL IN: one sentence with the survey (14 editorial / 75 plain of the legacy 89 dashboards), one that it only applies to
`variant: "hero"` and an invalid value is dropped with `INVALID_PROP_VALUE`, and one naming navigator-svelte FEAT-1086 as the renderer.

```json
{"id": "hero", "component": "InfoCard", "variant": "hero", "title": "Labor Billing", "titleStyle": "editorial"}
```
```

### FILL IN checklist

- [ ] The three sentences above, ≤ 120 chars per line like the rest of the page.

---

## Acceptance Criteria

- [ ] Subsection present with both values, the default, the survey counts and the example.
- [ ] `parrot sdd techwiki check` passes.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/a2ui-hero-title-style.spec.md --root .`

---

## Test Specification

None (docs).

---

## Agent Instructions

Commit as `docs(a2ui-hero-title-style): TASK-6159 — titleStyle on the System A page`. Never push.

---

## Completion Note

Subsection added before Map bubbles; no version claimed. `parrot sdd techwiki check`: Docs: required — ok.
