# TASK-6307: Fail-closed per-host endpoint allow-list (`allowedPrefixes`)

**Feature**: FEAT-1004 — Linked host-fetch hardening (allow-list, row cap, reactive hosts)
**Spec**: `sdd/specs/linked-fetch-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:12d0dd90b529` (ledger, severity major)

---

## Context

Spec §2 Overview "Fail-closed per-host allow-list" and §3 Module 1. Today a host-served linked source is admitted by
the endpoint regex (`isSafeHostEndpoint`) plus the exact origin/pathname check. A surface author can therefore aim
every viewer's credentialed POST at any same-host path, including a mutating one (confused deputy,
issue:12d0dd90b529). Decision 2026-12-10 (Jesus Lara): `HostConfig` gains a **required**
`allowedPrefixes: readonly string[]`, enforced fail-closed in `normalizeHosts` (lane construction) and again in
`fetchHostSource` (defence in depth, before `headers()`).

---

## Scope

**Ladder**: R7 · reuses `isSafeHostEndpoint` (`linked/types.ts:72`) and the existing host-drop → snapshot-only path
(`linked/index.ts:185-200`, `:212-219`) · est. 25 LOC

- Add the exported guard `isHostAllowList(value)` and the module-private matcher `endpointAllowed(endpoint, prefixes)`
  to `linked/fetch.ts`.
- Add the required `allowedPrefixes` to `fetchHostSource`'s `opts` and reject a non-admitted endpoint right after the
  regex check, **before** the URL build and before `opts.headers()`. Update its docstring.
- Add `allowedPrefixes: readonly string[]` to `HostConfig` (`linked/index.ts:52`), update the two doc comments.
- `normalizeHosts`: after the base-URL check, drop a host whose list fails `isHostAllowList` with one `console.warn`
  naming the host id, and store a frozen **copy** of the list for kept hosts.
- Pass `allowedPrefixes: host.allowedPrefixes` at the `fetchHostSource` call site (`linked/index.ts:362-366`).
- Update every existing host-config literal and `fetchHostSource` call in the tests to declare
  `allowedPrefixes: ['/reports']`. This is the only change to existing tests (AC8). Add the new tests below and
  the type assertion.

**NOT in scope**: the row cap and the `res.url` comment (TASK-6308); `A2UISurface.svelte` reactivity and its new test
(TASK-6309); wiki pages (TASK-6310); any Python file; `linked/types.ts` (unchanged — the regex is reused, not edited);
a `maxFetchRows` option; a predicate allow-list.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts` | MODIFY | `isHostAllowList`, `endpointAllowed`, `opts.allowedPrefixes` + check, docstring |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `HostConfig.allowedPrefixes`, `normalizeHosts`, call site, import, doc comments |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts` | MODIFY | `ALLOW` on every host call; new allow-list tests |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.test.ts` | MODIFY | `allowedPrefixes` on every host literal; new lane tests |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.linked.test.ts` | MODIFY | `HOSTS` fixture gains `allowedPrefixes` (fixture only) |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/host-types.test-d.ts` | MODIFY | `@ts-expect-error` on a `HostConfig` without `allowedPrefixes` |

---

## Codebase Contract (Anti-Hallucination)

Paths below are relative to `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/`.

### Verified Imports
```ts
// linked/fetch.ts
import { isSafeHostEndpoint } from './types';                          // verified: linked/fetch.ts:3
import type { HostDataSource, LinkedDataSource, Row } from './types';  // verified: linked/fetch.ts:4
// linked/index.ts — extend this line with isHostAllowList
import { fetchHostSource, fetchSource, fetchSourceData, SourceUnavailable } from './fetch'; // verified: linked/index.ts:19
// linked/host-types.test-d.ts
import type { HostDataSource, LinkedSources } from '$lib/types/generated/LinkedSources'; // verified: host-types.test-d.ts:4
// HostConfig is exported from linked/index.ts:52 → `import type { HostConfig } from './index';`
```

### Existing Signatures to Use
```ts
// linked/types.ts:72
export function isSafeHostEndpoint(endpoint: unknown): endpoint is string;   // regex at :66, no '%', no '.'-segments
// linked/fetch.ts
export class HostEndpointRejected extends Error { constructor(public readonly endpoint: unknown) } // :121-126
export async function fetchHostSource(src: HostDataSource, params: Record<string, unknown>,
  opts: { baseUrl: string; headers: () => HeadersInit; refresh?: boolean }): Promise<Row[]>; // :148-152
//   :153 regex check · :156-165 URL build + origin/pathname check · :166 `const headers = opts.headers();`
// linked/index.ts
export type HostConfig = { baseUrl: string; headers: () => HeadersInit };   // :52 (doc comment :51)
//   LinkedLaneOptions.hosts doc comment :61-62, field :63
function normalizeHosts(hosts: Record<string, HostConfig> | undefined): Map<string, HostConfig>; // :185 (doc :184)
//   :190 `if (!cfg || typeof cfg.baseUrl !== 'string' || typeof cfg.headers !== 'function') continue;`
//   :191-196 try { const url = new URL(cfg.baseUrl); const ok = …; if (ok) out.set(id, cfg); } catch {}
//   :361-366 `const host = hostFor(src) as HostConfig;` → fetchHostSource(src, {...}, { baseUrl: host.baseUrl,
//            headers: host.headers, refresh: forceRefresh || undefined })
//   :468 existing warn style: console.warn(`a2ui linked lane: …`)
// linked/index.test.ts — fetch is mocked with importOriginal spread (:17-25), so real exports of fetch.ts survive;
//   mocks come from vi.hoisted at :11 (`fetchSourceMock, fetchSourceDataMock, fetchHostSourceMock`);
//   helpers in describe('host sources (FEAT-972)') :438: HOSTS :440, host() :442, make(sources, hosts) :455,
//   statuses() :466, settle() :467.
```

### Does NOT Exist
- ~~`HostConfig.allowedPrefixes`~~, ~~`isHostAllowList`~~, ~~`endpointAllowed`~~, ~~`allowEndpoint`~~ — you create the
  first three; `allowEndpoint` is rejected by the spec (no predicate form).
- ~~`LinkedLaneOptions.maxFetchRows`~~ / ~~an `opts.maxFetchRows` on `fetchHostSource`~~ — not added (spec §1 Deferred).
- ~~a `logger` in the TS lane~~ — use `console.warn` in the existing `a2ui linked lane: …` form.
- ~~a wildcard prefix~~ — `'/'` fails `isSafeHostEndpoint`, so it is unusable by construction; do not special-case it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.test.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.linked.test.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/host-types.test-d.ts", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts#isSafeHostEndpoint",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts#fetchHostSource",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts#HostEndpointRejected",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts#HostConfig",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts#normalizeHosts",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts#createLinkedLane"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Order inside `fetchHostSource` is a security property. The order is regex, then allow-list, then URL build and
  origin/pathname, then `opts.headers()`, then `fetch`. A rejected source must never obtain credentials.
- Prefix matching is at a **segment boundary**: `endpoint === prefix || endpoint.startsWith(prefix + '/')`. A plain
  `startsWith(prefix)` would let `/reports` admit `/reportsX`, which is exactly what AC2 forbids.
- `normalizeHosts` drops a host for a bad base URL silently (as today) but **warns** for an unusable allow-list,
  because that is the new failure FEAT-972 embedders will hit on upgrade.
- TypeScript strict; match surrounding formatting (2-space indent in `linked/`, no prettier).

### References in Codebase
- `linked/index.ts:468-482` — the `console.warn` wording style.
- `linked/fetch.test.ts:280-292` — the "never reaches fetch / headers never called" assertion pattern.

---

## Implementation Blueprint

Paths relative to `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/`.

### Steps (in order)
1. Add `isHostAllowList` + `endpointAllowed` to `linked/fetch.ts` after `HostEndpointRejected` — *why*: both checks
   must be importable by `index.ts` (guard) and used by `fetchHostSource` (matcher) without a new file.
2. Extend `fetchHostSource`'s `opts` and insert the allow-list check under the regex check — *why*: spec §2 point 2,
   check before `headers()`.
3. Update `HostConfig`, its doc comments, the import line, `normalizeHosts` and the call site in `linked/index.ts`
   — *why*: spec §2 point 1, fail-closed at lane construction; the lane must forward the list.
4. Update the test fixtures, then add the new tests — *why*: AC8 (existing behaviour unchanged) and AC1–AC4.
5. Run the Validation Commands; `pnpm exec svelte-check` is not a gate (pre-existing errors elsewhere) — the
   `host-types` typecheck wrapper is.

### `linked/fetch.ts` (MODIFY) — guard + matcher
```ts
// occurrences: 1 (verified: grep -c 'export async function fetchHostSource(' linked/fetch.ts)
// BEFORE — insert the two functions ABOVE the docstring that starts
//   `/**\n * Fetch one host-served source (FEAT-972): …` (verified: linked/fetch.ts:128-129), i.e. right after
//   the closing `}` of `class HostEndpointRejected` (:126).

/**
 * True when `value` is a usable host allow-list (FEAT-1004): a non-empty array whose every entry passes
 * `isSafeHostEndpoint`. Anything else — undefined, a string, `[]`, `['/']`, `['reports']`, `['/a/../b']` — is false,
 * so a host without a usable list is never fetched (fail-closed).
 */
export function isHostAllowList(value: unknown): value is readonly string[] {
  return Array.isArray(value) && value.length > 0 && value.every((entry) => isSafeHostEndpoint(entry));
}

/** True when `endpoint` equals one of `prefixes` or continues it at a segment boundary (`prefix + '/'`). */
function endpointAllowed(endpoint: string, prefixes: readonly string[]): boolean {
  return prefixes.some((prefix) => endpoint === prefix || endpoint.startsWith(`${prefix}/`));
}
```
**Why this shape**: the spec fixes both names and the segment-boundary rule. `isHostAllowList` is exported because
`normalizeHosts` uses it; `endpointAllowed` stays private (no criterion needs it public).

### `linked/fetch.ts` (MODIFY) — `fetchHostSource`
```ts
// occurrences: 1 (verified: grep -c ' * The descriptor is untrusted, so — in this order and BEFORE `headers()` is called — the endpoint must pass the' linked/fetch.ts)
// REPLACE the docstring lines :130-131 so the order reads: "… the endpoint must pass the allow-list, the host's
//   `allowedPrefixes` must be usable and admit it (FEAT-1004), the URL is built with the URL parser, …". Keep the rest.

// occurrences: 1 (verified: grep -c 'opts: { baseUrl: string; headers: () => HeadersInit; refresh?: boolean },' linked/fetch.ts)
// REPLACE (linked/fetch.ts:151):
  opts: { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[]; refresh?: boolean },

// occurrences: 1 (verified: grep -c 'if (!isSafeHostEndpoint(src.endpoint)) throw new HostEndpointRejected(src.endpoint);' linked/fetch.ts)
// AFTER — insert below that line (linked/fetch.ts:153):
  if (!isHostAllowList(opts.allowedPrefixes) || !endpointAllowed(src.endpoint, opts.allowedPrefixes)) {
    throw new HostEndpointRejected(src.endpoint);
  }
```
**Why**: the re-check holds when `fetchHostSource` is called directly with an unusable list (AC3, last sentence).
`src.endpoint` is already narrowed to `string` by the regex guard above.

### `linked/index.ts` (MODIFY)
```ts
// occurrences: 1 (verified: grep -c "import { fetchHostSource, fetchSource, fetchSourceData, SourceUnavailable } from './fetch';" linked/index.ts)
// REPLACE (linked/index.ts:19):
import { fetchHostSource, fetchSource, fetchSourceData, isHostAllowList, SourceUnavailable } from './fetch';

// occurrences: 1 each (verified: grep -c on each line) — REPLACE :51-52:
/** Where one host serves its sources from (FEAT-972) and which endpoint paths it may be asked for (FEAT-1004).
 *  `allowedPrefixes` is a fail-closed allow-list: a non-empty array whose every entry passes `isSafeHostEndpoint`.
 *  An endpoint is admitted when it equals an entry or starts with `entry + '/'`. A host whose list is missing,
 *  empty or malformed is treated as not configured: its sources stay on their snapshot. Host endpoints must be
 *  read-only and POST-safe — every viewer POSTs to them on open and on each refresh. */
export type HostConfig = { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[] };

// REPLACE the LinkedLaneOptions.hosts comment :61-62 so it also says: "… and a host without a usable
//   `allowedPrefixes` (FEAT-1004) are dropped. A source whose id is not here stays snapshot-only."

// occurrences: 1 (verified) — REPLACE the normalizeHosts doc comment :184:
/** Keep only usable host configs: own keys, an absolute https base URL (http only on localhost), a headers function,
 *  and a usable `allowedPrefixes` (FEAT-1004, warned when missing). A kept host holds a frozen copy of its list. */

// occurrences: 1 (verified: grep -c '      if (ok) out.set(id, cfg);' linked/index.ts) — REPLACE :194:
      if (!ok) continue;
      if (!isHostAllowList(cfg.allowedPrefixes)) {
        console.warn(`a2ui linked lane: host '${id}' has no usable allowedPrefixes; its sources stay on their snapshot`);
        continue;
      }
      out.set(id, { ...cfg, allowedPrefixes: Object.freeze([...cfg.allowedPrefixes]) });

// occurrences: 1 (verified: grep -c '          headers: host.headers,' linked/index.ts)
// AFTER — insert below `headers: host.headers,` (linked/index.ts:364):
          allowedPrefixes: host.allowedPrefixes,
```
**Why**: the copy is what makes AC3's last sentence true (mutating the embedder's array cannot widen a live lane).
`continue` inside the `try` is fine: it is inside the `for` loop.

### `linked/fetch.test.ts` (MODIFY)
```ts
// occurrences: 1 (verified: grep -c '  fetchHostSource,' linked/fetch.test.ts) — AFTER :8 add `  isHostAllowList,`
//   (keep the import list's alphabetical-ish order: it goes after `fetchSourceData,`).
// occurrences: 1 (verified: grep -c "  const BASE = 'https://trusted.example/api';" linked/fetch.test.ts)
// AFTER :278:
  const ALLOW = ['/reports'];
// Then add `allowedPrefixes: ALLOW` to EVERY existing fetchHostSource opts object in this describe: the calls at
//   :284, :303, :317, :331, :341, :342, :349, :356, and the shared `opts` at :361 (used by the calls at :363, :365).
//   Verified: grep -n 'fetchHostSource(' linked/fetch.test.ts → 284 303 317 331 341 342 349 356 363 365.

// New tests — append inside describe('fetchHostSource') before its closing `});` (after the 204/404 test, :366):
  it('an endpoint outside allowedPrefixes never reaches headers() or fetch', async () => {
    // FILL IN: spy fetch + vi.fn headers; ALLOW=['/reports'] with endpoint '/orders/1/cancel' → rejects
    //   HostEndpointRejected; neither spy called — bounded by AC1
  });
  it('allowedPrefixes matches at a segment boundary', async () => {
    // FILL IN: '/reports' admits '/reports' and '/reports/42/sources/sales/data' (fetch mocked to {rows:[]});
    //   rejects '/reportsX/1' and '/report' with no fetch — bounded by AC2
  });
  it('an unusable allowedPrefixes admits nothing', async () => {
    // FILL IN: for each of undefined, '/reports', [], ['/'], ['reports'], ['/a/../b'], ['/%2e'] (cast `as never`)
    //   → HostEndpointRejected, headers and fetch never called — bounded by AC3
  });
  it('isHostAllowList', () => {
    // FILL IN: true for ['/reports'], ['/a', '/b/c']; false for the unusable values above — bounded by AC3
  });
```

### `linked/index.test.ts` (MODIFY)
```ts
// occurrences: 1 each (verified: grep -c on each literal) — add `allowedPrefixes: ['/reports']` to the host-config
//   literals at :440 (HOSTS), :475, :476, :487, :543, :544 and :695. The :475/:476 cases exist to test a BAD baseUrl:
//   giving them a valid allow-list keeps them testing the baseUrl rule (AC8).

// New tests — append inside describe('host sources (FEAT-972)') after it('host id selects the base URL') (:540-554):
  it('host without a usable allow-list stays snapshot-only and is warned', async () => {
    // FILL IN: warn = vi.spyOn(console, 'warn').mockImplementation(() => {}); for each unusable list
    //   (missing, '/reports', [], ['/'], ['reports']) → make({ b: host() }, { default: { baseUrl:
    //   'https://host.example/api', headers: () => ({}), allowedPrefixes: <value> } } as never); start; settle;
    //   statuses(updates,'b') === ['snapshot']; fetchHostSourceMock not called; warn called with a message
    //   containing "host 'default'" — bounded by AC3
  });
  it('endpoint outside the host allow-list reports error and keeps rows', async () => {
    // FILL IN: const actual = await vi.importActual<typeof import('./fetch')>('./fetch');
    //   fetchHostSourceMock.mockImplementation(actual.fetchHostSource); const net = vi.spyOn(globalThis, 'fetch');
    //   make({ b: host({ endpoint: '/orders/1/cancel' } as Partial<HostDataSource>) }) with HOSTS; start;
    //   vi.waitFor → statuses include 'error', the error update has rows === null; net not called — bounded by AC1
  });
  it('the lane forwards a copy of the allow-list', async () => {
    // FILL IN: const list = ['/reports']; fetchHostSourceMock.mockResolvedValue([]); make({ b: host() },
    //   { default: { baseUrl: 'https://host.example/api', headers: () => ({}), allowedPrefixes: list } } as never);
    //   start; waitFor 1 call; opts = mock.calls[0][2]; expect(opts.allowedPrefixes).toEqual(['/reports']) and
    //   .not.toBe(list); list.push('/orders'); expect(opts.allowedPrefixes).toEqual(['/reports']) — bounded by AC3
  });
```

### `A2UISurface.linked.test.ts` (MODIFY)
```ts
// occurrences: 1 (verified: grep -c "    reportbuilder: { baseUrl: 'https://rb.example/api', headers: () => ({ Authorization: 'Bearer h' }) }," A2UISurface.linked.test.ts)
// REPLACE :379:
    reportbuilder: {
      baseUrl: 'https://rb.example/api',
      headers: () => ({ Authorization: 'Bearer h' }),
      allowedPrefixes: ['/reports'],
    },
```
**Why**: the fixture endpoint is `/reports/42/sources/sales/data`; without the list the existing host tests would
fall back to snapshots (AC8). No other change in this file. TASK-6309 adds its test here after you.

### `linked/host-types.test-d.ts` (MODIFY)
```ts
// occurrences: 1 (verified: grep -c "import type { HostDataSource, LinkedSources } from '\$lib/types/generated/LinkedSources';" linked/host-types.test-d.ts)
// AFTER :4:
import type { HostConfig } from './index';
// occurrences: 1 (verified: grep -c 'void missing;' linked/host-types.test-d.ts) — BEFORE :28 insert:
const allowed = { baseUrl: 'https://rb.example/api', headers: () => ({}), allowedPrefixes: ['/reports'] } satisfies HostConfig;
// @ts-expect-error — allowedPrefixes is required (FEAT-1004)
const unlisted: HostConfig = { baseUrl: 'https://rb.example/api', headers: () => ({}) };
// AFTER `void missing;` add:
void allowed;
void unlisted;
```

### FILL IN checklist
- [ ] `fetch.test.ts` — four new `it` bodies; bounded by AC1, AC2, AC3
- [ ] `index.test.ts` — three new `it` bodies; bounded by AC1, AC3
- [ ] every existing host literal/call carries `allowedPrefixes` (grep `baseUrl:` in the three test files); AC8

---

## Acceptance Criteria

- [ ] Spec AC1: an endpoint outside the list → `HostEndpointRejected`, `headers()` and `fetch` never called; lane
      reports `error` and keeps rows.
- [ ] Spec AC2: segment-boundary matching (`/reports` vs `/reportsX/1`, `/report`).
- [ ] Spec AC3: unusable list → host dropped, sources `snapshot`, no request, one `console.warn` naming the host id;
      direct `fetchHostSource` call rejects before `headers()`; kept host holds a copy.
- [ ] Spec AC4: `HostConfig` without `allowedPrefixes` is a type error (`host-types.test-d.ts`).
- [ ] Spec AC8: every existing FEAT-972 host test passes; only `allowedPrefixes` was added to them.
- [ ] No public symbol beyond `isHostAllowList` and `HostConfig.allowedPrefixes`.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_runtime.py -q`
- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_refresh.py -q`
- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_surface.py -q`
- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_host_types.py -q`

(The wrappers skip when `pnpm` / `ui/node_modules` are absent — a skip is NOT a pass: install the UI deps in the
worktree's `packages/ai-parrot-server/ui` and run them for real; report in the Completion Note if impossible.)

**Known pre-existing failure (`issue:459df0a859b6`)**: the surface wrapper also runs `A2UINode.test.ts`, where 2
FEAT-611 format tests fail on a non-en-US host (`es_ES` here) on the untouched base; the file passes 22/22 with
`LC_ALL=en_US.UTF-8`. Run the wrappers with `LC_ALL=en_US.UTF-8`. **Do NOT edit `A2UINode.test.ts`**: it is not in
this task's file list, and a delivery that touches it is rejected.

---

## Test Specification

See the Implementation Blueprint's new `it` stubs: `fetch.test.ts` (4), `index.test.ts` (3), `host-types.test-d.ts`
(1 `@ts-expect-error`).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug linked-fetch-tech-debt --feature-id FEAT-1004`).
2. Read the spec; verify the Codebase Contract anchors (`grep -c`) before editing.
3. Set this task `in-progress` in `sdd/tasks/index/linked-fetch-tech-debt.json` and commit only the index.
4. Implement from the blueprint; complete every `FILL IN`.
5. Run the Validation Commands; commit only the six listed files.
6. Close with the close script and fill the Completion Note.

---

## Completion Note


- Task: TASK-6307
- Feature: linked-fetch-tech-debt
- Implementation SHA: 1642511b081b4ad00da191479635c849aa310a06
- Closed at (UTC): 2026-12-10T00:25:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 (this execution; 5 earlier ones blocked by issue:459df0a859b6) · Duration: 261.5s · Tokens: 1632916/11478 |
