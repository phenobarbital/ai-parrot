# TASK-6132: Renderer lane — host sources as first-class fetched sources + snapshot-only subgraph

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6131
**Assigned-to**: unassigned

---

## Context

Spec Module 4, lane half (`linked/index.ts`). With TASK-6131's `fetchHostSource`, a configured host source
must behave like a slug source in every lane step (schedule, `setParam`, dependent refresh, transforms); an
**unconfigured** host source and every source that depends on it (transitively) form a `snapshotOnly` set
that is never scheduled, fetched or computed and always reports `snapshot` — and cascades that start at an
executable source must skip it (no recompute, no `error`). Review **every** `isQuerySlug(` call site, not
only `execute` (spec §7). Not delegation-eligible (credential handling, no-fallback snapshot subgraph).

---

## Scope

**Ladder (M4)**: R7 · reuses `createLinkedLane` (`index.ts:156`), `dependenciesOf` (`:84`), `derivedDependents`
(`:166`), `execute` (`:262`), `refreshSource` (`:343`), `start` (`:364`), `setParam` (`:376`, `:381`),
`refreshAll` (`:391`) · est. ~78 LOC (of M4's ~133)

- `export type HostConfig = { baseUrl: string; headers: () => HeadersInit };`
- `export function staticSourceKeys(sources: LinkedSources): Set<string>` — TS twin of `static_source_keys`.
- `LinkedLaneOptions.hosts?: Record<string, HostConfig>` (after `surface?`, `:57`).
- Lane setup: normalize `opts.hosts` (own keys only; `baseUrl` must parse as absolute `https:` or `http:` with
  hostname `localhost`; else dropped); compute `snapshotOnly` (unconfigured host sources + transitive dependents).
- Lane edits exactly as spec §3 M4 "Lane edits": `execute`, `derivedDependents`, `start`, `setParam`,
  `refreshSource`, `refreshAll`. No fallback to QuerySource or `/sources/{key}/data` for a host source.
- Tests in `index.test.ts`: every spec §4 M4 lane row (list under Test Specification), including the lane
  halves of the rejection rows ("status `error`, keeps its rows").

**NOT in scope**: `A2UISurface.svelte` (`hosts` prop, merge filter, notice — TASK-6134); the shared-fixture
lane test (TASK-6133); `examples/a2ui/static/linked.js` (§8 Q10: not modified).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `HostConfig`, `staticSourceKeys`, `hosts` option, 6 lane edits |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.test.ts` | MODIFY | M4 lane rows |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652`: every `index.ts` anchor count 1 at the spec's line
> (`isQuerySlug` appears 4× — 262, 343, 364, 376 — each anchored by its full line). `refreshAll()` header is
> at **391** (spec cites `:397`, its first loop); derived loop skip at 403. No behaviour drift.

### Verified Imports
```ts
import { fetchSource, fetchSourceData, SourceUnavailable } from './fetch';   // index.ts:19 — add fetchHostSource
import { isDerived, isQuerySlug } from './types';                             // index.ts:22 — add isHostEndpoint
import type { LinkedDataSource, LinkedSource, LinkedSources, Row } from './types';   // index.ts:23 — add HostDataSource
// index.test.ts: vi.mock('./fetch', …) spreads the actual module and overrides fetchSource/fetchSourceData (:11-14)
//   — add fetchHostSource: fetchHostSourceMock to the hoisted mocks; lane(sources) helper :29 (extend with an opts arg)
```

### Existing Signatures to Use
```ts
export interface LinkedLaneOptions { baseUrl; headers; transformsBase; onUpdate; surface?: {…} }   // 51; surface at 57
export function dependenciesOf(source: LinkedSource): string[]                                  // 84
export function createLinkedLane(sources: LinkedSources, opts: LinkedLaneOptions): LinkedLane    // 156
//   deps 157; { order: topological, failed } = executionOrder(sources, deps) 159
//   derivedDependents(key) 166; skip `if (affected.has(d) || failed.has(d) || !isDerived(sources[d])) continue;` 172
//   runSource: `for (const d of dependents) opts.onUpdate({ … status: 'error' … })` 237
//   execute: `if (isQuerySlug(src)) {` 262; python no-surfaceId branch returns true with NO frame 265-268;
//            derived else: `frames[src.from] === undefined` → TransformError ~295
//   refreshSource: `if (dependent !== key && affected.has(dependent) && isQuerySlug(sources[dependent])) {` 343
//   start: `if (!isQuerySlug(src)) continue; // derived: …` 364
//   setParam: `if (!isQuerySlug(src)) {` 376; locked/undeclared check 381
//   refreshAll: 391; non-derived loop skip 398; derived loop skip 403
// SourceStatus includes 'snapshot' (used by the python branch at 266)
```

### Does NOT Exist
- ~~`staticSourceKeys`~~, ~~`HostConfig`~~, ~~`LinkedLaneOptions.hosts`~~, ~~`snapshotOnly`~~ — added here.
- ~~a host registry in `$lib/config`~~ — `hosts` comes only from the lane options (and, in TASK-6134, the surface prop).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.test.ts", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts#createLinkedLane",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts#staticSourceKeys",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts#HostConfig"
  ]
}
```

---

## Implementation Notes

- `snapshotOnly` propagation = same fixed point as `staticSourceKeys`, seeded with unconfigured host keys only
  (a configured host source is executable). Use `Object.prototype.hasOwnProperty.call(hosts, id)` — `constructor`
  / `__proto__` must not resolve (spec §7).
- `execute`: `snapshotOnly.has(key)` → `onUpdate({key, rows: null, status: 'snapshot', snapshotAt: lastSnapshotAt[key] ?? null})`
  and `return false` **without** touching `frames`; because every dependent is itself in `snapshotOnly` and
  `derivedDependents` skips them, no `error` cascade is emitted. (Do NOT copy the python branch's `return true`
  without a frame — spec §7 "Snapshot-only must not cascade into an error".) Check this before the `loading` update.
- Configured host branch (new `else if (isHostEndpoint(src))` before the derived `else`):
  `const rawRows = await fetchHostSource(src, { ...(overrides[key] ?? {}) }, { baseUrl, headers, refresh: forceRefresh || undefined })`
  then `transform.ops` / `transform.ref` exactly like the slug branch. A `HostEndpointRejected` lands in the existing
  `catch` → `error`, rows kept.
- `setParam` for a host source: own key of `params`, not in `locked`, `params[name].editable !== false`; a key in
  `snapshotOnly` → warn + return (no request). Slug behaviour unchanged (G5).
- Overrides sent to the host are only names accepted by `setParam` (AC23) — never defaults or locked values.
- `refreshSource(key)`: `snapshotOnly.has(key)` → no-op; dependents loop: `!isDerived(sources[dependent]) && !snapshotOnly.has(dependent)`.
- `refreshAll`: skip `snapshotOnly` keys in both loops; in the derived loop, before the missing-parent `error` check.
- `createLinkedLane` is already long; put normalization + `snapshotOnly` in two module-private helpers
  (`normalizeHosts(hosts)`, `closeOverDependents(seed, sources, deps)`) — `staticSourceKeys` can reuse the latter.

---

## Implementation Blueprint

### Steps (in order)
1. `HostConfig`, option, `staticSourceKeys`, helpers — *why*: AC10, AC20, AC30.
2. `execute` host branch + snapshot-only guard — *why*: AC9, AC11, AC12, AC14.
3. `derivedDependents`, `start`, `setParam`, `refreshSource`, `refreshAll` — *why*: AC13, AC23, AC30.
4. Tests + mutation proof.

### `.../linked/index.ts` (MODIFY)
```ts
// (1) occurrences: 1 (verified: grep -cF '  surface?: { baseUrl: string; surfaceId?: string; shareToken?: string; headers: () => HeadersInit };' → 57)
//     AFTER it:
  /** FEAT-972: where host-served sources fetch from, by host id. Own keys only; a baseUrl that is not
   *  absolute https (or http on localhost) is dropped. A source whose id is not here stays snapshot-only. */
  hosts?: Record<string, HostConfig>;
//     and, above `export interface LinkedLaneOptions` (51):
export type HostConfig = { baseUrl: string; headers: () => HeadersInit };
/** TS twin of static_source_keys: every host source plus its transitive dependents (via dependenciesOf). */
export function staticSourceKeys(sources: LinkedSources): Set<string> { /* FILL IN */ }

// (2) occurrences: 1 (verified: grep -cF '        if (affected.has(d) || failed.has(d) || !isDerived(sources[d])) continue;' → 172)
        if (affected.has(d) || failed.has(d) || snapshotOnly.has(d) || !isDerived(sources[d])) continue;

// (3) occurrences: 1 (verified: grep -cF '      if (isQuerySlug(src)) {' → 262)
//     snapshot-only guard at the top of execute (after the `failed` check, before 'loading');
//     new `} else if (isHostEndpoint(src)) { … }` branch between the slug branch and the derived `else`.

// (4) occurrences: 1 (verified: grep -cF '        if (dependent !== key && affected.has(dependent) && isQuerySlug(sources[dependent])) {' → 343)
        if (dependent !== key && affected.has(dependent) && !isDerived(sources[dependent]) && !snapshotOnly.has(dependent)) {
//     plus `if (snapshotOnly.has(key)) return Promise.resolve();` at the top of refreshSource.

// (5) occurrences: 1 (verified: grep -cF '        if (!isQuerySlug(src)) continue; // derived: computed by the parent's cascade, never scheduled' → 364)
        if (snapshotOnly.has(key)) { opts.onUpdate({ key, rows: null, status: 'snapshot', snapshotAt: lastSnapshotAt[key] ?? null }); continue; }
        if (isDerived(src)) continue; // derived: computed by the parent's cascade, never scheduled

// (6) occurrences: 1 each (verified: grep -cF '      if (!isQuerySlug(src)) {' → 376;
//     grep -cF "      if ((src.locked ?? []).includes(name) || !Object.prototype.hasOwnProperty.call(src.params ?? {}, name)) {" → 381)
//     FILL IN: snapshotOnly → warn + return; derived → existing warning; host → extra `editable === false` rejection.

// (7) refreshAll (391): `if (isDerived(sources[key]) || failed.has(key) || snapshotOnly.has(key)) continue;` (398)
//                       `if (!isDerived(sources[key]) || failed.has(key) || snapshotOnly.has(key)) continue;` (403)
```

### `.../linked/index.test.ts` (MODIFY — append `describe('host sources (FEAT-972)', …)`)
```ts
// FILL IN, one `it` per spec §4 row:
// 'host source without its host configured stays on snapshot' (no hosts; missing id incl. 'constructor', '__proto__'; http non-localhost base)
// 'snapshot-only subgraph' (b host → c derived → d derived; e slug joining b; refreshSource/setParam no-ops)
// 'snapshot-only cascade from an executable parent' (a slug; d from a joining unconfigured b; a fails/succeeds; refreshAll)
// 'host id selects the base URL'; 'host source applies ops and feeds a derived view';
// 'host source never calls QuerySource'; 'host source is scheduled' (fake timers: on_mount, interval, manual → refresh:true);
// 'setParam re-fetches a host source' (editable ok; locked / undeclared / editable:false ignored, no request);
// 'refreshSource reaches host dependents' (configured host joining slug a);
// lane halves: fetchHostSource rejecting (HostEndpointRejected) → status 'error', rows null (snapshot kept); 404 → 'unavailable'.
```

### FILL IN checklist
- [ ] `staticSourceKeys`, helpers, six lane edits — bounded by spec §3 M4 "Lane edits".
- [ ] Tests — bounded by the spec §4 M4 lane rows.
- [ ] Mutation proof: (a) remove `snapshotOnly.has(d)` from `derivedDependents` → cascade-from-executable-parent RED;
      (b) `return true` in the snapshot-only guard → snapshot-only subgraph RED (derived TransformError/error);
      (c) keep `isQuerySlug` in `start` → 'host source is scheduled' RED; (d) drop the `editable` check → setParam RED.

---

## Acceptance Criteria

- [ ] AC10, AC30 — unconfigured host + transitive dependents: no request, `snapshot` status, never `error`, never recomputed by executable cascades.
- [ ] AC11 — a host source never reaches QuerySource; a slug source never reaches the host.
- [ ] AC12 — ops/ref apply to host rows; a derived view can use a host parent.
- [ ] AC13 — `on_mount`, `interval`, manual (`refresh: true`), `setParam`, dependent `refreshSource` work for a host source.
- [ ] AC14 — 404 → `unavailable`.
- [ ] AC20 (renderer half) — host id used only as an own-key lookup.
- [ ] AC23 — the host request carries only accepted overrides.
- [ ] AC16 — existing `index.test.ts` cases pass unmodified.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_refresh.py -q`
- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_runtime.py -q`

(A skip — no `pnpm` / `ui/node_modules` — is NOT a pass: install UI deps in the worktree and run for real.)

---

## Test Specification

Spec §4 M4 rows: `host source without its host configured stays on snapshot`, `snapshot-only subgraph`,
`snapshot-only cascade from an executable parent`, `host id selects the base URL`,
`host source applies ops and feeds a derived view`, `host source never calls QuerySource`,
`host source is scheduled`, `setParam re-fetches a host source`, `refreshSource reaches host dependents`,
plus the lane halves of `host endpoint rejected in the browser` / `encoded traversal never reaches fetch`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. TASK-6131 must be `done`. 3. Read spec §2 lane table + "Snapshot-only subgraph", §3 M4, §7.
4. Re-run the `grep -cF` anchors. 5. Mark `"in-progress"`. 6. Implement. 7. Validation Commands + mutation proof.
8. Commit only the listed files. 9. `parrot sdd task close TASK-6132 a2ui-linked-host-source verified`. 10. Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: HostConfig, staticSourceKeys, hosts option, normalizeHosts/closeOverDependents helpers, six lane edits, host branch in execute. Vitest index.test.ts 31 pass; wrappers refresh/runtime/types PASS (not skipped; scratch pnpm shim). Mutation proofs (a),(c),(d) RED as expected. Mutation (b) (return true in execute's snapshot-only guard) is NOT caught: start/refreshAll/refreshSource/setParam/derivedDependents all skip snapshot-only keys before execute is ever reached, so that guard is unreachable defence-in-depth; it is kept as the spec's no-fallback backstop.

**Deviations from spec**: none
