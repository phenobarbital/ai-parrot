# TASK-6134: `A2UISurface` — trusted `hosts` prop, static-key merge filter, static-source notice

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6132, TASK-6133
**Assigned-to**: unassigned

---

## Context

Spec Module 7. `A2UISurface` is the trust boundary for host configuration: it gains an optional `hosts` prop
(from the embedding application only — never from the envelope, never from `config`) and forwards it to
`createLinkedLane`. A server `/refresh` merges the returned `dataModel` over the visible one; the server
returns a static source's stored snapshot untouched, so the merge must skip every key of
`staticSourceKeys(sources)` or it would overwrite live host rows. A static source on snapshot shows a notice
that does not tell the viewer to save the surface (saving never enables a host source). Not
delegation-eligible (trust boundary + reactive Svelte state).

---

## Scope

**Ladder (M7)**: R6 · reuses `A2UISurface.svelte` props (`:39`), lane options (`:147`), server-refresh merge
(`:211`), snapshot notice (`:239`) · est. ~20 LOC

- `$props()` gains `hosts?: Record<string, HostConfig>`; `createLinkedLane(resolved, { …, hosts, … })`.
- `serverRefresh`: copy only keys NOT in `staticSourceKeys(sources)`.
- Notice for a `snapshot` status whose key is in `staticSourceKeys(sources)`:
  `{key}: saved data — as of {snapshotAt ?? 'never'} (live data is not available in this view)`; every other
  `snapshot` key keeps today's "(save the surface to refresh live)".
- Tests in `A2UISurface.linked.test.ts`: `hosts prop reaches the lane`, `server refresh keeps live host rows`.

**NOT in scope**: `ChatBubble.svelte:1171`, `InfographicCanvas.svelte:358` (not modified — without `hosts`
their host sources stay on the snapshot); any `$lib/config` host registry.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte` | MODIFY | prop, option, merge filter, notice |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.linked.test.ts` | MODIFY | two M7 rows |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652`: the four `A2UISurface.svelte` anchors count 1 at the spec's lines. No drift.

### Verified Imports
```ts
import { createLinkedLane, currentParams, LINKED_LANE_CONTEXT, FILTER_CONTEXT, type LinkedLane, type SourceUpdate,
         type FilterController } from './linked';            // A2UISurface.svelte:21-29 — add staticSourceKeys, type HostConfig
import { getDataSources, type Row } from './linked/types';   // :20
// linked/index.ts re-exported via './linked' — confirm `staticSourceKeys` / `HostConfig` are exported from the
// barrel (`linked/index.ts` IS the barrel: createLinkedLane is imported from './linked').
```

### Existing Signatures to Use
```svelte
<!-- A2UISurface.svelte (0a49e54652) -->
let { envelope, persistedSurfaceId, transformsBase, shareToken }: { envelope: A2UIEnvelope; persistedSurfaceId?: string; transformsBase?: string; shareToken?: string } = $props();   <!-- 34-39 -->
let sources = $derived(getDataSources(envelope.createSurface));                                       <!-- 96 -->
createLinkedLane(resolved, { baseUrl, headers, transformsBase, surface: {…} (147), onUpdate })        <!-- 143-147 -->
if (surface?.dataModel) baseDataModel = { ...baseDataModel, ...structuredClone(surface.dataModel) };  <!-- 211 -->
{key}: saved data — as of {status.snapshotAt ?? 'never'} (save the surface to refresh live)            <!-- 239 -->
```
`A2UISurface.linked.test.ts`: `envelopeWithSource(overrides)` (:24), features mock (:6-19), cases from :134
(pattern for serverRefresh: `it('serverRefresh posts the live params and applies the returned dataModel'` :308).

### Does NOT Exist
- ~~`A2UISurface` prop `hosts`~~ — added here.
- ~~a host map in `config` (`ui/src/lib/config.ts:51`)~~ — none is added; `hosts` comes only from the prop.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.linked.test.ts", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Compute `let staticKeys = $derived(sources ? staticSourceKeys(sources) : new Set<string>())` once and use it in
  both the merge filter and the notice.
- Merge filter: `Object.fromEntries(Object.entries(surface.dataModel).filter(([k]) => !staticKeys.has(k)))`, then
  the existing spread + `structuredClone`.
- The lane is created inside `untrack(...)`; read `hosts` there exactly as `persistedSurfaceId` / `shareToken` are read
  (no new reactivity on `hosts`).
- Do not read `hosts` from `envelope`, `config` or anywhere else (AC31).

---

## Implementation Blueprint

### Steps (in order)
1. Prop + option — *why*: AC31.
2. Merge filter — *why*: AC32.
3. Notice — *why*: AC31 (notice half).
4. Tests + mutation proof.

### `.../a2ui/A2UISurface.svelte` (MODIFY)
```svelte
<!-- (1) occurrences: 1 (verified: grep -cF '	}: { envelope: A2UIEnvelope; persistedSurfaceId?: string; transformsBase?: string; shareToken?: string } = $props();' → 39) -->
		hosts,
	}: { envelope: A2UIEnvelope; persistedSurfaceId?: string; transformsBase?: string; shareToken?: string; hosts?: Record<string, HostConfig> } = $props();

<!-- (2) occurrences: 1 (verified: grep -cF '				surface: { baseUrl: config.apiBaseUrl, surfaceId: persistedSurfaceId, shareToken, headers: getAuthHeaders },' → 147) -->
<!--     add on the next line: -->
				hosts,

<!-- (3) occurrences: 1 (verified: grep -cF '		if (surface?.dataModel) baseDataModel = { ...baseDataModel, ...structuredClone(surface.dataModel) };' → 211) -->
<!--     FILL IN: same statement over the static-filtered dataModel -->

<!-- (4) occurrences: 1 (verified: grep -cF "						{key}: saved data — as of {status.snapshotAt ?? 'never'} (save the surface to refresh live)" → 239) -->
<!--     FILL IN: {#if staticKeys.has(key)} … (live data is not available in this view) {:else} today's text {/if} -->
```

### `.../a2ui/A2UISurface.linked.test.ts` (MODIFY — append a `describe('host sources (FEAT-972)', …)`)
```ts
// FILL IN, spec §4 M7 rows:
// 'hosts prop reaches the lane' — load the M5 fixture from disk; <A2UISurface envelope hosts={{reportbuilder: {baseUrl:'https://rb.example/api', headers: () => ({Authorization:'Bearer h'})}}}>
//    → exactly one POST to https://rb.example/api/reports/42/sources/sales/data with that header;
//    without hosts → no host request, notice contains "live data is not available in this view" and NOT "save the surface";
//    a python-transformed slug source in the same surface without persistedSurfaceId keeps the "save the surface" text
// 'server refresh keeps live host rows' — lane loaded live rows for host b + derived c; /refresh returns older b/c rows and
//    fresh slug a rows → only a updated; b/c rows and their status timestamps unchanged
```

### FILL IN checklist
- [ ] Merge filter + notice — bounded by spec §3 M7 skeleton.
- [ ] Two test bodies — bounded by spec §4 M7 rows.
- [ ] Mutation proof: (a) drop `hosts,` from the lane options → 'hosts prop reaches the lane' RED; (b) remove the merge filter →
      'server refresh keeps live host rows' RED; (c) keep the old notice for static keys → notice assertion RED.

---

## Acceptance Criteria

- [ ] AC31 — optional `hosts` prop forwarded to `createLinkedLane`, taken from nowhere else; static notice never says "save the surface".
- [ ] AC32 — a server `/refresh` never overwrites a static key's rows; slug keys merge as today.
- [ ] AC16 — existing `A2UISurface.linked.test.ts` / `A2UISurface.test.ts` cases pass unmodified.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_surface.py -q`

(A skip — no `pnpm` / `ui/node_modules` — is NOT a pass.)

---

## Test Specification

Spec §4 rows `hosts prop reaches the lane`, `server refresh keeps live host rows` (M7).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. TASK-6132 and TASK-6133 must be `done`. 3. Read spec §2 "Trusted host configuration" and "Server refresh never
   overwrites live host rows", §3 M7, §7 "`hosts` is a trust boundary". 4. Re-run the `grep -cF` anchors.
5. Mark `"in-progress"`. 6. Implement. 7. Validation Commands + mutation proof. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6134 a2ui-linked-host-source verified`. 10. Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: hosts prop forwarded to the lane (read nowhere else), refresh merge skips staticSourceKeys, static notice. Vitest A2UISurface dir: 19 files / 276 tests pass; wrapper test_vitest_a2ui_linked_surface PASS (not skipped). Mutations (a)(b)(c) RED. Extra tests: no-hosts notice, python-transform slug keeps 'save the surface' text.

**Deviations from spec**: none
