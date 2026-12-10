# TASK-6310: Documentation — host allow-list, row cap and reactive `hosts` in the two A2UI wiki pages

**Feature**: FEAT-1004 — Linked host-fetch hardening (allow-list, row cap, reactive hosts)
**Spec**: `sdd/specs/linked-fetch-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6307, TASK-6308, TASK-6309
**Assigned-to**: unassigned
**Discovered-from**: `issue:12d0dd90b529` (ledger, severity major)

---

## Context

Spec §10 (docs policy `required`) and §3 Module 4, AC9. Issue:12d0dd90b529 offered "document that host endpoints must
be read-only and POST-safe" as one remedy. The chosen design is the fail-closed allow-list, **and** the docs must
still state that requirement. Both pages that describe the FEAT-972 host contract must now describe `allowedPrefixes`
and its upgrade impact, reactive `hosts`, and the row cap.

---

## Scope

**Ladder**: R6 · reuses the existing pages `wiki/outputs/a2ui-linked-surfaces.md:84` and
`wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md:588` · est. 0 code LOC

- `wiki/outputs/a2ui-linked-surfaces.md` (the `host_endpoint` section, from the "**`host` is an identifier**"
  paragraph at :83 through the wire-contract table at :97-108):
  - the host map entry is `{baseUrl, headers, allowedPrefixes}`;
  - the allow-list rule: non-empty, every entry passes the endpoint regex, segment-boundary match. A missing, empty
    or malformed list means the host is not configured (snapshot only) and a `console.warn` names the host id. An
    endpoint outside the list reports `error`, keeps rows and sends nothing;
  - **host endpoints must be read-only and POST-safe** (idempotent, no side effects), because every viewer POSTs
    to them on open and on each refresh;
  - the wire table's `200` row: at most 5000 rows are kept (the first ones), with a warning beyond that;
  - an **upgrade note** for FEAT-972 embedders: `allowedPrefixes` is now required, a TypeScript compile error flags
    it, and JavaScript callers fall back to snapshots until they add it;
  - replacing the `hosts` prop recreates the lane, refetching every source; in-place mutation is not observed;
    pass a stable object.
- `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` §8b (:582-612):
  - the "`hosts` map" bullet (:588) shows `{baseUrl, headers, allowedPrefixes}` and the fail-closed rule;
  - the "Check before any credential is obtained" bullet gains the allow-list step between the regex and the URL
    build;
  - the "Response" bullet gains the 5000-row cap;
  - one sentence on the read-only/POST-safe requirement, and one on `hosts` replacement.
- Keep each page's existing frontmatter and structure. Edit the host passages; do not restructure the pages.

**NOT in scope**: any code or test file; the FEAT-972 spec (historical, not edited); new wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-linked-surfaces.md` | MODIFY | host section: allow-list, read-only requirement, row cap, reactive hosts, upgrade note |
| `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` | MODIFY | §8b bullets: allow-list step, row cap, read-only requirement, reactive hosts |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None (documentation only).

### Existing Signatures to Use
```ts
// What the pages must describe — as implemented by TASK-6307..6309 (verify in the feature branch before writing):
export type HostConfig = { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[] }; // linked/index.ts
export function isHostAllowList(value: unknown): value is readonly string[];   // linked/fetch.ts
export const DEFAULT_MAX_FETCH_ROWS = 5000;                                     // linked/fetch.ts:14
// A2UISurface `hosts` prop: replacing it recreates the lane (A2UISurface.svelte lane $effect)
```
```text
wiki/outputs/a2ui-linked-surfaces.md:83-86   "**`host` is an identifier, never an address.** … The renderer holds a map from identifier to `{baseUrl, headers}` …"
wiki/outputs/a2ui-linked-surfaces.md:97-108  "Wire contract of the host endpoint:" table (Request / params / Auth / 200 / 204 / 404 / other)
wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md:582  "## 8b. Host-served sources (`host_endpoint`)"
wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md:588  "- **`hosts` map, from the embedding application only.** `Record<hostId, {baseUrl, headers: () => HeadersInit}>`"
```

### Does NOT Exist
- ~~a wildcard / allow-all prefix~~ — `/` is unusable by construction; do not document one.
- ~~a per-host `maxFetchRows`~~ — the cap is fixed at 5000.
- ~~a predicate `allowEndpoint` option~~ — not implemented.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/a2ui-linked-surfaces.md", "action": "MODIFY"},
    {"path": "wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Describe what the code on the feature branch does. Re-read `linked/fetch.ts`, `linked/index.ts` and the
  `A2UISurface` effect after TASK-6307..6309 land, and correct any wording that drifted.
- Repository files outside the wiki bundle are cited by path in backticks, as the pages already do.
- Use the spec's AC2 examples for the segment rule: `/reports` admits `/reports/42/sources/sales/data`, not
  `/reportsX/1`.

---

## Implementation Blueprint

### Steps (in order)
1. Read both pages' host passages and the implemented code — *why*: the docs must match the merged behaviour.
2. Edit `a2ui-linked-surfaces.md` — *why*: AC9, primary reference for surface authors and embedders.
3. Edit the renderer guide §8b — *why*: AC9, the checklist other renderer implementations follow.
4. Run the Validation Command — *why*: §10 pages must pass the techwiki check.

### `wiki/outputs/a2ui-linked-surfaces.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'The renderer holds a map from identifier to `{baseUrl, headers}` supplied by the embedding application (the' wiki/outputs/a2ui-linked-surfaces.md) -->
<!-- REPLACE the paragraph :83-86 so it reads `{baseUrl, headers, allowedPrefixes}`, then AFTER it insert: -->
**`allowedPrefixes` is a fail-closed allow-list (FEAT-1004).** …
<!-- FILL IN: the rule, the not-configured fallback + console.warn, the error outcome for an endpoint outside the
     list, the read-only/POST-safe requirement, the upgrade note, and the hosts-replacement sentence — bounded by AC9 -->

<!-- In the wire-contract table, REPLACE the `| 200 |` row's right cell so it adds: "at most 5000 rows are kept (the
     first ones); beyond that the renderer warns" -->
```

### `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c -F -- '- **`hosts` map, from the embedding application only.**' wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md) -->
<!-- REPLACE the bullet :588-591 so the type reads `Record<hostId, {baseUrl, headers: () => HeadersInit, allowedPrefixes: readonly string[]}>`
     and add: a host without a usable list is not configured (snapshot only, warned); replacing `hosts` recreates
     the lane. -->
<!-- FILL IN: in "Check before any credential is obtained", insert "the endpoint is admitted by the host's
     `allowedPrefixes` (equal to an entry or under `entry + '/'`)" between the regex step and the URL build;
     in "Response", add the 5000-row cap; add the read-only/POST-safe sentence — bounded by AC9 -->
```

### FILL IN checklist
- [ ] linked-surfaces page: allow-list paragraph, upgrade note, `200` row cap; AC9
- [ ] renderer guide §8b: hosts bullet, check-order step, response cap, read-only sentence; AC9

---

## Acceptance Criteria

- [ ] Spec AC9: both pages describe `allowedPrefixes` (shape, segment rule, fail-closed default, upgrade note),
      `hosts` replacement, the 5000-row cap, and state that host endpoints must be read-only and POST-safe.
- [ ] `parrot sdd techwiki check --spec sdd/specs/linked-fetch-tech-debt.spec.md --root .` passes.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/linked-fetch-tech-debt.spec.md --root .`

---

## Test Specification

Documentation only — no tests.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug linked-fetch-tech-debt --feature-id FEAT-1004`).
2. TASK-6307, TASK-6308 and TASK-6309 must be `done`; read their merged code first.
3. Set this task `in-progress`; edit the two pages; run the Validation Command; commit only the two pages; close
   with the close script and fill the Completion Note.

---

## Completion Note


- Task: TASK-6310
- Feature: linked-fetch-tech-debt
- Implementation SHA: 6b44bbd159acfb1dc6f17182d32b61ac4133be89
- Closed at (UTC): 2026-12-10T00:37:32+00:00
- Fix commits: 6b44bbd159acfb1dc6f17182d32b61ac4133be89

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:0f1745e6a48128c6bc1feedb (upgrade note missing from the renderer guide; fixed in 6b44bbd159) |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 66.9s · Tokens: 523688/2516 |
