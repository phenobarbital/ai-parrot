# TASK-6309: Recreate the linked lane when `A2UISurface`'s `hosts` prop is replaced

**Feature**: FEAT-1004 — Linked host-fetch hardening (allow-list, row cap, reactive hosts)
**Spec**: `sdd/specs/linked-fetch-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6307
**Assigned-to**: unassigned
**Discovered-from**: `issue:87f2e4362ea6` (ledger, severity minor)

---

## Context

Spec §2 Overview "Reactive `hosts`", §3 Module 3. issue:87f2e4362ea6 item 1: the lane `$effect` in `A2UISurface`
tracks only `sources` and reads `hosts` inside `untrack`. `hosts` supplied or changed after mount therefore never
recreate the lane, and host sources stay snapshot-only. The fix reads `hosts` in the effect's tracked prologue, next
to `sources`. The existing cleanup already stops the old lane.

---

## Scope

**Ladder**: R6 · reuses Svelte 5 `$effect` dependency tracking (`untrack` already at `A2UISurface.svelte:149`) ·
est. 3 LOC

- Read `hosts` into a local beside `const resolved = sources;` and pass that local to `createLinkedLane`.
- Update the effect comment and the `hosts` prop docstring. Replacing the object recreates the lane; in-place mutation
  is not observed.
- Add two tests to `describe('host sources (FEAT-972)')` in `A2UISurface.linked.test.ts`.

**NOT in scope**: observing in-place mutation of `hosts` (spec §1 Non-Goals); the allow-list (TASK-6307, which already
added `allowedPrefixes` to this test file's `HOSTS` fixture); the row cap (TASK-6308); any change to
`linked/index.ts`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte` | MODIFY | track `hosts` in the lane effect; docstring + comment |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.linked.test.ts` | MODIFY | two tests for late / replaced `hosts` |

---

## Codebase Contract (Anti-Hallucination)

Paths relative to `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/`. The file indents with tabs.

### Verified Imports
```ts
// A2UISurface.svelte — no new import; HostConfig already imported:
//   import { …, type HostConfig, } from './linked';              // verified: A2UISurface.svelte:30-31
// A2UISurface.linked.test.ts — already imported:
import { fireEvent, render, screen, waitFor } from '@testing-library/svelte'; // verified: A2UISurface.linked.test.ts:3
import A2UISurface from './A2UISurface.svelte';                              // verified: :23
// @testing-library/svelte ^5.4.2 (package.json:71): `render()` returns `{ rerender }`; `await rerender(props)`
//   updates ONLY the props you pass (partial update).
```

### Existing Signatures to Use
```svelte
<!-- A2UISurface.svelte -->
	let { envelope, persistedSurfaceId, transformsBase, shareToken, hosts }: { …; hosts?: Record<string, HostConfig>; } = $props(); <!-- :36-49 -->
		/** FEAT-972: host-served source endpoints — supplied by the embedding application only (never the envelope). */ <!-- :47 -->
	let sources = $derived(getDataSources(envelope.createSurface));   <!-- :106 -->
	$effect(() => {                                                    <!-- :144 -->
		// `sources` is the ONLY tracked dependency: `start()` may call `onUpdate` synchronously, which   <!-- :145 -->
		// reads and writes `statuses` / `baseDataModel` — tracking those would re-run this effect forever <!-- :146 -->
		// (effect_update_depth_exceeded).                                                                 <!-- :147 -->
		const resolved = sources;                                      <!-- :148 -->
		return untrack(() => { … createLinkedLane(resolved, { …, hosts, onUpdate … }); created.start();
		                       return () => { created.stop(); if (lane === created) lane = undefined; }; });  <!-- :149-175 -->
	});
```
```ts
// A2UISurface.linked.test.ts, inside describe('host sources (FEAT-972)') (:373):
//   HOSTS (:378, with allowedPrefixes after TASK-6307), hostEnvelope() (:383), hostFetch(refresh?) (:397),
//   callsTo(spy, fragment) (:127). Snapshot notice test id: `notice-snapshot-<key>` (used at :418).
//   Host rows render the text 'LIVE-EU'; the host URL is https://rb.example/api/reports/42/sources/sales/data.
```

### Does NOT Exist
- ~~a `hostsVersion` / `reconfigure()` API on the lane~~ — recreation is the effect re-running; add nothing.
- ~~deep tracking of `hosts`~~ — do not `$state.snapshot` or iterate it in the tracked prologue; one read only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.linked.test.ts", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts#createLinkedLane"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Svelte 5 runes only. Keep everything else inside `untrack` exactly as it is. Tracking `statuses` or `baseDataModel`
  causes `effect_update_depth_exceeded` (see the existing comment).
- **The new test must rerender with ONLY `hosts`.** `rerender({ envelope: …, hosts })` with a new envelope object
  would recreate the lane through `sources` and pass even without the fix. Mutation check: revert the one-line
  tracked read, and the first new test must go red.

---

## Implementation Blueprint

Paths relative to `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/`.

### Steps (in order)
1. Replace the `hosts` prop docstring — *why*: tells embedders replacement is observed and mutation is not.
2. Update the effect comment, add the tracked read, pass the local — *why*: issue item 1, spec AC5.
3. Add the two tests — *why*: AC5. The first test is the regression guard for item 1.

### `A2UISurface.svelte` (MODIFY)
```svelte
<!-- occurrences: 1 (verified: grep -c '/** FEAT-972: host-served source endpoints — supplied by the embedding application only (never the envelope). */' A2UISurface.svelte) -->
<!-- REPLACE :47 (two tabs indent): -->
		/** FEAT-972 / FEAT-1004: host-served source endpoints — supplied by the embedding application only (never the
		 *  envelope). Replacing the object recreates the linked lane; mutating it in place is not observed. */

<!-- occurrences: 1 (verified: grep -c '// `sources` is the ONLY tracked dependency: `start()` may call `onUpdate` synchronously, which' A2UISurface.svelte) -->
<!-- REPLACE the comment :145-147 and the read :148 with: -->
		// `sources` and `hosts` are the ONLY tracked dependencies (FEAT-1004: a replaced `hosts` object recreates the
		// lane): `start()` may call `onUpdate` synchronously, which reads and writes `statuses` / `baseDataModel` —
		// tracking those would re-run this effect forever (effect_update_depth_exceeded).
		const resolved = sources;
		const resolvedHosts = hosts;

<!-- occurrences: `hosts,` = 2 (:41 prop destructure, :160). Edit ONLY the one directly below
     `surface: { baseUrl: config.apiBaseUrl, surfaceId: persistedSurfaceId, shareToken, headers: getAuthHeaders },`
     (verified: A2UISurface.svelte:159, 1 occurrence). REPLACE :160 (four tabs indent): -->
				hosts: resolvedHosts,
```
**Why**: reading the prop in the tracked prologue makes it a dependency. The value is captured before `untrack`, so
the lane gets the same object the effect tracked.

### `A2UISurface.linked.test.ts` (MODIFY)
```ts
// occurrences: 1 (verified: grep -c "  it('server refresh keeps live host rows', async () => {" A2UISurface.linked.test.ts)
// BEFORE — insert above that `it` (inside describe('host sources (FEAT-972)')):
  it('hosts supplied after mount recreate the lane', async () => {
    const spy = hostFetch();
    const { rerender } = render(A2UISurface, { envelope: hostEnvelope() });
    await waitFor(() => expect(screen.getByTestId('notice-snapshot-sales')).toBeInTheDocument());
    expect(callsTo(spy, 'rb.example')).toHaveLength(0);
    await rerender({ hosts: HOSTS }); // ONLY hosts — see Key Constraints
    await waitFor(() => expect(screen.getAllByText('LIVE-EU').length).toBeGreaterThan(0));
    expect(callsTo(spy, 'https://rb.example/api/reports/42/sources/sales/data')).toHaveLength(1);
  });

  it('replacing hosts points the lane at the new host', async () => {
    // FILL IN: render with HOSTS; wait for LIVE-EU; rerender({ hosts: { reportbuilder: { baseUrl:
    //   'https://rb2.example/api', headers: () => ({}), allowedPrefixes: ['/reports'] } } }); make hostFetch (or a
    //   local spy) answer rb2.example too; expect a call to https://rb2.example/api/reports/42/sources/sales/data
    //   — bounded by AC5 ("replacing hosts stops the previous lane": after the rerender, no new rb.example call)
  });
```
**Why**: the first test is the issue's regression guard (late `hosts`). The second shows that replacement takes
effect.

### FILL IN checklist
- [ ] second test body; bounded by AC5

---

## Acceptance Criteria

- [ ] Spec AC5: mounted without `hosts`, then `rerender({ hosts })` → host fetch + live rows; replacing `hosts` points
      the lane at the new config and the old lane is stopped.
- [ ] All existing `A2UISurface.linked.test.ts` / `A2UISurface.test.ts` / `A2UINode.test.ts` tests pass (no
      `effect_update_depth_exceeded`).

## Validation Commands

- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_surface.py -q`

(A skip — no `pnpm` / `ui/node_modules` — is NOT a pass.)

**Known pre-existing failure (`issue:459df0a859b6`)**: the surface wrapper also runs `A2UINode.test.ts`, where 2
FEAT-611 format tests fail on a non-en-US host (`es_ES` here) on the untouched base. Run the wrapper with
`LC_ALL=en_US.UTF-8`. **Do NOT edit `A2UINode.test.ts`**: it is not in this task's file list.

---

## Test Specification

Two `it` blocks in the blueprint above.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug linked-fetch-tech-debt --feature-id FEAT-1004`).
2. TASK-6307 must be `done`; confirm `HOSTS` in the test file carries `allowedPrefixes` before you start.
3. Set this task `in-progress`; implement; run the Validation Commands; commit only the two listed files; close
   with the close script and fill the Completion Note.

---

## Completion Note


- Task: TASK-6309
- Feature: linked-fetch-tech-debt
- Implementation SHA: 24dc9e1e9ae7cb39329b92cd8c5833a42328163e
- Closed at (UTC): 2026-12-10T00:35:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 388.7s · Tokens: n/a |
| validation_note | Merge-tier validation was fully cached (issue:1043e31925da); the 5 wrappers were run by hand on 24dc9e1e9a: 5 passed, 0 skipped. |
