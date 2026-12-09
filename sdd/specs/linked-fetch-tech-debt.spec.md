---
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [a2ui, linked-surfaces, renderer, security]
e2e:
  policy: none
  reason: Renderer-only changes to the host fetch lane and the A2UISurface effect, covered by deterministic vitest suites with a stubbed fetch. No server, deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/outputs/a2ui-linked-surfaces.md, wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md]
  api_modules: []
---

# Feature Specification: Linked host-fetch hardening (allow-list, row cap, reactive hosts)

**Feature ID**: FEAT-1004
**Date**: 2026-12-10
**Author**: Jesus Lara (via `/sdd-fix fixgroup:57b675295db9`)
**Status**: approved
**Target version**: 2.3.x (next release after 2.3.0)

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-972 (`sdd/specs/a2ui-linked-host-source.spec.md`, merged in PR #2288) lets an A2UI surface declare a
`host_endpoint` source that the renderer fetches from the embedding application's own backend. Its review left
two ledger issues open against the renderer's host lane:

- **issue:12d0dd90b529 (major): confused deputy on mutating endpoints.** `HostConfig` is `{baseUrl, headers}`.
  The only endpoint filter is the path allow-list regex (`isSafeHostEndpoint`) plus the exact origin/pathname
  check. A surface author can name any same-host path, for example `/api/v1/orders/cancel`, and every viewer then
  POSTs `{params}` there with their own credentials, on open and on each refresh poll. No cross-origin leak
  exists (verified in the FEAT-972 review). The issue was escalated for a human decision between a per-host
  allow-list with a fail-closed default and documentation only.
- **issue:87f2e4362ea6 (minor):**
  1. `A2UISurface` reads `hosts` inside `untrack`, so `hosts` supplied or changed after mount never recreate the
     lane and host sources stay snapshot-only.
  2. `fetchHostSource` has no row cap, unlike the server lanes' `max_fetch_rows` (5000). A misbehaving host can
     push an unbounded array into the data model.
  3. (nit) The `res.url` origin check runs after the request is sent and is redundant with `redirect: 'error'`.

### Goals

- **G1**: A host receives requests only for endpoint paths its embedder explicitly allowed. A host configuration
  without a usable allow-list never fetches: it fails closed.
- **G2**: `hosts` supplied or replaced after `A2UISurface` mounts take effect, and the lane is recreated.
- **G3**: Rows from a host response are bounded by the same 5000-row cap (`DEFAULT_MAX_FETCH_ROWS`) as every other
  fetch lane.
- **G4**: The renderer docs state the allow-list contract and that host endpoints must be read-only and POST-safe.

### Non-Goals (explicitly out of scope)

- No Python or server-side change. The `HostDataSource` model, the endpoint regex, the wire contract
  (request/response table) and the contract fixtures are unchanged.
- No wildcard entry. `/` is not a valid prefix because it fails `isSafeHostEndpoint`, so an embedder lists the
  top-level segments it serves.
- Removing the `res.url` origin check (nit 3): rejected. FEAT-972 §2 step 3 mandates it as defence in depth, and
  it costs one comparison. It stays, with a comment saying why.
- Observing in-place mutation of a `hosts` object: only replacing the object is observed.
- Deferred: a per-host `maxFetchRows` override, until an embedder needs a cap other than 5000.
- Deferred: surfacing truncation in the source status (a live-rows `snapshot_truncated`), until a widget
  must show "truncated".
- Deferred: a predicate-form allow-list (`allowEndpoint(endpoint) => boolean`), until an embedder needs a
  non-prefix rule.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ef1a2e0838ffda8bb96bbacf9943ad2a33ffa167c58ac5fce1945531b2ed0038 evaluation_digest=sha256:1000c34b5f460015490854dd61aae25f0865b10d8176e2322a7005a3a6f83cfe rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Fail-closed per-host allow-list (issue:12d0dd90b529, decided 2026-12-10 by Jesus Lara).** `HostConfig` gains
a **required** `allowedPrefixes: readonly string[]`. A list is *usable* when it is a non-empty array and every
entry passes `isSafeHostEndpoint`, the same regex the endpoint itself must pass. A trailing `/`, a bare `/`, a
relative path, `.`/`..` segments and any `%` are therefore impossible. An endpoint is admitted when it **equals**
an entry or **continues it at a segment boundary** (`endpoint.startsWith(entry + '/')`). For example, `/reports`
admits `/reports` and `/reports/42/sources/sales/data` but not `/reportsX/1` or `/report`.

The rule is enforced in two places:

1. `normalizeHosts` (lane construction) drops a host whose list is missing or not usable, exactly like a host
   with a bad `baseUrl`. Its sources, and every source depending on them, stay on their snapshot and report
   `snapshot`, and nothing is requested. It warns once per dropped host with `console.warn`, naming the host id,
   so an embedder upgrading from FEAT-972 sees why host data stopped. It stores a copy of the list, so later
   mutation of the embedder's array cannot widen it.
2. `fetchHostSource` re-checks it as defence in depth. In order, and before `headers()` is called: endpoint
   regex, then allow-list, then URL construction and the exact origin/pathname check. A failure throws
   `HostEndpointRejected`, and no request is sent. In the lane this reports `error` and keeps the rows.

Making the field required in the type turns an un-upgraded TypeScript embedder into a compile error, not a
silent snapshot.

**Row cap (issue:87f2e4362ea6 item 2).** `fetchHostSource` returns at most `DEFAULT_MAX_FETCH_ROWS` rows. Beyond
that it keeps the first 5000 in order and emits one `console.warn` naming the source and both counts. This
mirrors `apply_python_transform`'s `out.head(max_rows)` + warning (`pytransform.py:111-113`). The cap applies to
raw rows, before `transform.ops`/`transform.ref`, which matches how QuerySource lanes cap the fetch.

**Reactive `hosts` (item 1).** The `A2UISurface` lane effect reads `hosts` in its tracked prologue, next to
`sources`, and passes that value into `createLinkedLane` inside `untrack`. A new `hosts` object re-runs the
effect: the existing cleanup stops the old lane and a new one starts. In-place mutation is not observed, and the
prop docstring says so.

**`res.url` check (item 3).** It is kept, with a comment explaining that it guards platforms or test doubles that
do not honour `redirect: 'error'`, which FEAT-972 §2 step 3 requires.

### Component Diagram

```
embedding app ──hosts prop──→ A2UISurface ($effect tracks sources + hosts)
                                   │
                                   └──→ createLinkedLane ──normalizeHosts (drop host without usable allowedPrefixes)
                                              │
                                              └──→ fetchHostSource: regex → allow-list → URL/origin → headers() → POST
                                                        └──→ ≤ DEFAULT_MAX_FETCH_ROWS rows → transform → dataModel
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `isSafeHostEndpoint` (`linked/types.ts:72`) | uses | validates every allow-list entry |
| `normalizeHosts` (`linked/index.ts:185`) | modifies | adds the allow-list condition and copies the list |
| `fetchHostSource` (`linked/fetch.ts:148`) | modifies | new required `opts.allowedPrefixes`; check before `headers()`; row cap |
| `DEFAULT_MAX_FETCH_ROWS` (`linked/fetch.ts:14`) | uses | the cap value |
| `A2UISurface` lane `$effect` (`A2UISurface.svelte:144-175`) | modifies | `hosts` becomes a tracked dependency |

### Data Models

```ts
// linked/index.ts — the only changed type
export type HostConfig = { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[] };
```

### New Public Interfaces

```ts
// linked/fetch.ts
export function isHostAllowList(value: unknown): value is readonly string[];
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Host allow-list (fail-closed) | R7 | `isSafeHostEndpoint` — verified: `linked/types.ts:72`; host drop → snapshot-only path — verified: `linked/index.ts:185-200`, `:212-219`. Nothing covers a per-host path allow-list: Does NOT Exist `HostConfig.allowedPrefixes`, `isHostAllowList` (query: `grep -rn -E 'allowedPrefixes\|allowEndpoint\|isHostAllowList\|endpointAllowed' packages/ai-parrot-server/ui/src packages/ai-parrot/src` → 0 hits) | G1, AC1–AC4, AC8 | 1 exported guard, 1 private matcher, 1 type field, 3 call-site edits | ~25 |
| M2: Host row cap + `res.url` comment | R6 | `DEFAULT_MAX_FETCH_ROWS` — verified: `linked/fetch.ts:14`; truncation semantics — `pytransform.py:111-113` | G3, AC6, AC7 | one slice + one warn at the existing return; one comment at `:173` | ~6 |
| M3: Reactive `hosts` in `A2UISurface` | R6 | Svelte 5 `$effect` dependency tracking; `untrack` already used at `A2UISurface.svelte:149` | G2, AC5 | one tracked read + pass-through + docstring | ~3 |
| M4: Renderer docs | R6 | existing pages `wiki/outputs/a2ui-linked-surfaces.md:84`, `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md:588` | G4, AC9 | prose edits to two existing pages | 0 code |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 1 · deferred 3 · est. new LOC ~34

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here
  goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | `HostConfig` field, `isHostAllowList` signature, segment-boundary rule, check order and the `HostEndpointRejected` error are all fixed below | — |
| M2 | yes | slice to `DEFAULT_MAX_FETCH_ROWS`, keep order, one `console.warn` with the source name and both counts | — |
| M3 | yes | read `hosts` beside `sources` before `untrack`; pass it through | — |
| M4 | yes | page sections and required statements fixed in AC9 | — |

### Module 1: Host allow-list (fail-closed)
- **Path**: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts`, `.../linked/index.ts`
- **Responsibility**: Admit a host only with a usable `allowedPrefixes` list, and admit an endpoint only under it,
  before any credential is obtained.
- **Depends on**: existing `isSafeHostEndpoint`
- **Interface Skeleton**:
  ```ts
  // linked/index.ts  (modifies linked/index.ts:52)
  /** Where one host serves its sources from (FEAT-972) and which endpoint paths it may be asked for (FEAT-1004).
   *  `allowedPrefixes` is a fail-closed allow-list: a non-empty array whose every entry passes `isSafeHostEndpoint`.
   *  An endpoint is admitted when it equals an entry or starts with `entry + '/'`. A host whose list is missing,
   *  empty or malformed is treated as not configured: its sources stay on their snapshot. Host endpoints must be
   *  read-only and POST-safe — every viewer POSTs to them on open and on each refresh. */
  export type HostConfig = { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[] };

  // linked/index.ts  (modifies normalizeHosts, linked/index.ts:185 / :190 / :194)
  /** Keep only usable host configs: own keys, an absolute https base URL (http only on localhost), a headers
   *  function, and `isHostAllowList(cfg.allowedPrefixes)`. A host dropped for its allow-list is reported once with
   *  `console.warn` naming the host id. The kept config holds a frozen COPY of the list. */
  function normalizeHosts(hosts: Record<string, HostConfig> | undefined): Map<string, HostConfig>;

  // linked/index.ts  (modifies the fetchHostSource call, linked/index.ts:362-366)
  //   passes `allowedPrefixes: host.allowedPrefixes` next to `headers: host.headers`

  // linked/fetch.ts  (new export, next to HostEndpointRejected, linked/fetch.ts:121)
  /** True when `value` is a non-empty array whose every entry passes `isSafeHostEndpoint` (FEAT-1004).
   *  Anything else — undefined, a string, `[]`, `['/']`, `['reports']`, `['/a/../b']` — is false. */
  export function isHostAllowList(value: unknown): value is readonly string[];

  // linked/fetch.ts  (module-private)
  /** True when `endpoint` equals one of `prefixes` or starts with `prefix + '/'` (segment boundary). */
  function endpointAllowed(endpoint: string, prefixes: readonly string[]): boolean;

  // linked/fetch.ts  (modifies linked/fetch.ts:148-153)
  /** ... In this order and BEFORE `headers()` is called: the endpoint passes `isSafeHostEndpoint`; the host's
   *  `allowedPrefixes` passes `isHostAllowList` and admits the endpoint (`endpointAllowed`); the URL is built with
   *  the URL parser and its origin and exact pathname equal base + endpoint. Any failure throws
   *  `HostEndpointRejected` and sends nothing. At most `DEFAULT_MAX_FETCH_ROWS` rows are returned (M2). */
  export async function fetchHostSource(
    src: HostDataSource,
    params: Record<string, unknown>,
    opts: { baseUrl: string; headers: () => HeadersInit; allowedPrefixes: readonly string[]; refresh?: boolean },
  ): Promise<Row[]>;
  ```

### Module 2: Host row cap + `res.url` comment
- **Path**: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts`
- **Responsibility**: Bound host rows to `DEFAULT_MAX_FETCH_ROWS`; document why the `res.url` check stays.
- **Depends on**: Module 1 (same function, same file)
- **Interface Skeleton**:
  ```ts
  // linked/fetch.ts  (modifies the tail of fetchHostSource, linked/fetch.ts:173 and :176-178)
  //   :173 keeps its check; a comment above it: defence in depth for platforms or test doubles that do not honour
  //        redirect:'error' (FEAT-972 §2 step 3) — never removed.
  //   after parsing `{rows}`: when rows.length > DEFAULT_MAX_FETCH_ROWS → console.warn(
  //        `a2ui linked lane: host source '<name>' returned <n> rows; capped at <cap>`) and return the first <cap>
  //        rows in order (parity: pytransform.py:111-113 head(max_rows)). Otherwise the rows are returned untouched.
  ```

### Module 3: Reactive `hosts` in `A2UISurface`
- **Path**: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte`
- **Responsibility**: Recreate the linked lane when the `hosts` prop is replaced.
- **Depends on**: Module 1 (its test fixtures declare `allowedPrefixes`)
- **Interface Skeleton**:
  ```svelte
  <!-- A2UISurface.svelte (modifies :47 docstring, :148, :160) -->
  /** FEAT-972 / FEAT-1004: host-served source endpoints — supplied by the embedding application only (never the
   *  envelope). Replacing the object recreates the linked lane; mutating it in place is not observed. */
  hosts?: Record<string, HostConfig>;

  $effect(() => {
      // `sources` and `hosts` are the ONLY tracked dependencies …
      const resolved = sources;
      const resolvedHosts = hosts;
      return untrack(() => { /* … */ createLinkedLane(resolved, { /* … */ hosts: resolvedHosts, /* … */ }); });
  });
  ```

### Module 4: Renderer docs
- **Path**: `wiki/outputs/a2ui-linked-surfaces.md`, `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md`
- **Responsibility**: Document `allowedPrefixes`, the fail-closed rule, reactive `hosts`, the row cap and the
  read-only/POST-safe requirement on host endpoints.
- **Depends on**: none (written from this spec)

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `fetchHostSource rejects an endpoint outside allowedPrefixes before headers()` (`fetch.test.ts`) | M1 | `HostEndpointRejected`; `headers` spy and `fetch` spy never called |
| `allowedPrefixes matches at a segment boundary` (`fetch.test.ts`) | M1 | `/reports` admits `/reports` and `/reports/42/sources/sales/data`; rejects `/reportsX/1`, `/report` |
| `an unusable allowedPrefixes admits nothing` (`fetch.test.ts`) | M1 | `undefined` (cast), `'/reports'` (string), `[]`, `['/']`, `['reports']`, `['/a/../b']`, `['/%2e']` → `HostEndpointRejected`, no `headers()`, no `fetch` |
| `isHostAllowList` cases (`fetch.test.ts`) | M1 | the true/false cases of the skeleton docstring |
| `host without a usable allow-list stays snapshot-only` (`index.test.ts`) | M1 | each unusable list from the row above → status `snapshot`, rows kept, no `fetch`, one `console.warn` naming the host id |
| `endpoint outside the host allow-list reports error and keeps rows` (`index.test.ts`) | M1 | status `error`, previous rows kept, no `fetch` |
| `normalizeHosts copies the allow-list` (`index.test.ts`) | M1 | pushing a new valid prefix into the embedder's array after `createLinkedLane` does not admit an endpoint under it |
| `HostConfig requires allowedPrefixes` (`host-types.test-d.ts`) | M1 | `// @ts-expect-error` on a `HostConfig` literal without `allowedPrefixes` |
| `caps host rows at DEFAULT_MAX_FETCH_ROWS` (`fetch.test.ts`) | M2 | 5001 rows → first 5000 in order; one `console.warn` with name, 5001 and 5000 |
| `host rows at or under the cap are untouched` (`fetch.test.ts`) | M2 | 5000 rows → same array contents, no warn |
| `hosts supplied after mount recreate the lane` (`A2UISurface.linked.test.ts`) | M3 | mount without `hosts` → host source on snapshot, no host fetch; `rerender({hosts})` → host fetch, live rows rendered |

### Integration Tests
| Test | Description |
|---|---|
| existing `describe('fetchHostSource')` (`fetch.test.ts`) | FEAT-972 behaviour unchanged once calls pass `allowedPrefixes: ['/reports']` |
| existing `describe('host sources (FEAT-972)')` (`index.test.ts`, `A2UISurface.linked.test.ts`) | unchanged once each `HOSTS` / host-config literal declares `allowedPrefixes` covering its endpoints (`/reports`) |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_runtime.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_refresh.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_types.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_surface.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_host_types.py
markers: none

> The pytest wrappers run the vitest suites (`fetch.test.ts`, `index.test.ts`, `types.test.ts`,
> `A2UISurface.linked.test.ts`, the `host-types` typecheck), the same gate FEAT-972 used. They skip when `pnpm` or
> `ui/node_modules` is absent, and a skip is not a pass.

### Test Data / Fixtures

```ts
// Every existing host-config literal in fetch.test.ts / index.test.ts / A2UISurface.linked.test.ts gains
// allowedPrefixes: ['/reports'] — the FEAT-972 fixtures' endpoints are /reports/42/sources/sales/data and /reports/1/b.
// index.test.ts literals that exist to test a BAD baseUrl (:475-476, :487) also gain a valid allowedPrefixes, so
// they keep testing the baseUrl rule and not the allow-list.
```

---

## 5. Acceptance Criteria

- [ ] **AC1** — An endpoint not admitted by its host's `allowedPrefixes` makes `fetchHostSource` throw
      `HostEndpointRejected` without calling `headers()` or `fetch`. In the lane the source reports `error` and keeps
      its rows.
- [ ] **AC2** — Prefix matching is at a segment boundary: `/reports` admits `/reports` and
      `/reports/42/sources/sales/data`, and rejects `/reportsX/1` and `/report`.
- [ ] **AC3** — A host whose `allowedPrefixes` is missing, not an array, empty, or holds any entry failing
      `isSafeHostEndpoint` is dropped by `normalizeHosts`. Its sources and their dependents report `snapshot`, no
      request is made, and one `console.warn` names the host id. `fetchHostSource` called directly with such a list
      throws before `headers()`. A kept host holds a copy of its list: mutating the embedder's array after the lane is
      created never widens what it admits.
- [ ] **AC4** — A `HostConfig` literal without `allowedPrefixes` is a TypeScript error (`host-types.test-d.ts`).
- [ ] **AC5** — `A2UISurface` mounted without `hosts` and then re-rendered with `hosts` fetches the host source and
      renders its live rows. Replacing `hosts` stops the previous lane.
- [ ] **AC6** — A host response of more than 5000 rows yields exactly the first 5000 in order, and one
      `console.warn` names the source and both counts. Responses of 5000 rows or fewer are untouched.
- [ ] **AC7** — The `res.url` origin check is kept with an explanatory comment, and every existing redirect/origin
      test passes.
- [ ] **AC8** — Every existing FEAT-972 host test passes. Its only change is declaring `allowedPrefixes` in the
      host-config literals.
- [ ] **AC9** — Both §10 pages describe `allowedPrefixes` (shape, segment-boundary rule, fail-closed default and the
      upgrade note for FEAT-972 embedders), that replacing `hosts` recreates the lane, and the 5000-row cap. They also
      state that host endpoints **must be read-only and POST-safe**: idempotent, with no side effects, because every
      viewer POSTs to them on open and on each refresh.
- [ ] **AC10** — The Validation Contract suites pass, and no Python file changes.
- [ ] **AC11** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies. `HostConfig` gains a required field: this breaking change for external embedders is intended
      (decision 2026-12-10).

---

## 6. Codebase Contract

### Verified Imports
```ts
// linked/fetch.ts (existing)
import { isSafeHostEndpoint } from './types';                    // verified: linked/fetch.ts:3
import type { HostDataSource, LinkedDataSource, Row } from './types'; // verified: linked/fetch.ts:4
// linked/index.ts (existing — M1 extends it with isHostAllowList)
import { fetchHostSource, fetchSource, fetchSourceData, SourceUnavailable } from './fetch'; // verified: linked/index.ts:19
// A2UISurface.svelte (existing)
//   type HostConfig is imported from './linked'                // verified: A2UISurface.svelte:30-31
```

### Existing Class Signatures
```ts
// linked/fetch.ts
export const DEFAULT_MAX_FETCH_ROWS = 5000;                                   // line 14
export class HostEndpointRejected extends Error { constructor(public readonly endpoint: unknown) } // line 121
function headerRecord(init: HeadersInit): Record<string, string>;             // line 136
export async function fetchHostSource(src: HostDataSource, params: Record<string, unknown>,
  opts: { baseUrl: string; headers: () => HeadersInit; refresh?: boolean }): Promise<Row[]>; // lines 148-152
//   :153 regex check · :156-165 URL build + origin/pathname check · :166 headers() · :167-172 fetch POST redirect:'error'
//   :173 res.url origin check · :174 404 → SourceUnavailable · :175 204 → [] · :176 !ok → Error · :177-178 rows

// linked/types.ts
const HOST_ENDPOINT_RE = /^(?:\/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,127}){1,32}$/; // line 66
export function isSafeHostEndpoint(endpoint: unknown): endpoint is string;   // line 72

// linked/index.ts
export type HostConfig = { baseUrl: string; headers: () => HeadersInit };    // line 52
export interface LinkedLaneOptions { /* … */ hosts?: Record<string, HostConfig>; } // line 63
function normalizeHosts(hosts: Record<string, HostConfig> | undefined): Map<string, HostConfig>; // line 185
export function createLinkedLane(sources: LinkedSources, opts: LinkedLaneOptions): LinkedLane;  // line 207
//   :212 hostConfigs = normalizeHosts(opts.hosts) · :213 hostFor · :215-219 unconfigured → snapshotOnly
//   :361-366 host = hostFor(src); fetchHostSource(src, overrides, { baseUrl, headers, refresh })
//   :468-482 existing console.warn pattern ("a2ui linked lane: …")

// A2UISurface.svelte
//   :41 / :48 `hosts` prop · :144 lane $effect · :148 `const resolved = sources;` · :149 `return untrack(() => {`
//   :155-171 createLinkedLane(resolved, { … hosts, … }) · cleanup stops the lane

// packages/ai-parrot/src/parrot/outputs/a2ui/linked/pytransform.py:111-113 — cap parity reference:
//   if len(out) > max_rows: logger.warning(...); out = out.head(max_rows)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `isHostAllowList` | `normalizeHosts` | call | `linked/index.ts:190` |
| `allowedPrefixes` | `fetchHostSource` opts | lane call site | `linked/index.ts:362-366` |
| row cap | `DEFAULT_MAX_FETCH_ROWS` | constant | `linked/fetch.ts:14` |
| tracked `hosts` | `createLinkedLane` opts | `$effect` prologue | `A2UISurface.svelte:148`, `:160` |

### Does NOT Exist (Anti-Hallucination)
- ~~`HostConfig.allowedPrefixes`~~, ~~`isHostAllowList`~~, ~~`endpointAllowed`~~, ~~`allowEndpoint`~~ — none exist
  (query: `grep -rn -E 'allowedPrefixes|allowEndpoint|isHostAllowList|endpointAllowed' packages/ai-parrot-server/ui/src packages/ai-parrot/src` → 0 hits)
- ~~`LinkedLaneOptions.maxFetchRows`~~ — the lane never passes a cap; `fetchSource` takes `opts.maxFetchRows` but
  `createLinkedLane` calls it without one. Do not add one (deferred in §1).
- ~~a logger in the TS lane~~ — the lane warns with `console.warn` (`linked/index.ts:468`); there is no `logger`.
- ~~in-repo callers passing `hosts`~~ — none. Only external embedders and tests set it.

### Edit Sites (Blueprint Anchors)

Verified against: `d3c9b7c45b`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts` | MODIFY | `/** Raised before any request when the endpoint or the resolved URL fails the G3 checks (FEAT-972). */` (insert `isHostAllowList` + `endpointAllowed` after the class) | `fetch.ts:120` | 1 |
| same | MODIFY | `opts: { baseUrl: string; headers: () => HeadersInit; refresh?: boolean },` | `fetch.ts:151` | 1 |
| same | MODIFY | `if (!isSafeHostEndpoint(src.endpoint)) throw new HostEndpointRejected(src.endpoint);` | `fetch.ts:153` | 1 |
| same | MODIFY | `if (res.url && new URL(res.url).origin !== base.origin) throw new HostEndpointRejected(src.endpoint);` | `fetch.ts:173` | 1 |
| same | MODIFY | ``if (!res.ok) throw new Error(`host source '${src.name}' request failed (${res.status})`);`` then the `rows` return at `:177-178` (the `rows` return line alone occurs twice: `:117`, `:178`) | `fetch.ts:176` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `import { fetchHostSource, fetchSource, fetchSourceData, SourceUnavailable } from './fetch';` | `index.ts:19` | 1 |
| same | MODIFY | `export type HostConfig = { baseUrl: string; headers: () => HeadersInit };` | `index.ts:52` | 1 |
| same | MODIFY | `if (!cfg \|\| typeof cfg.baseUrl !== 'string' \|\| typeof cfg.headers !== 'function') continue;` | `index.ts:190` | 1 |
| same | MODIFY | `if (ok) out.set(id, cfg);` | `index.ts:194` | 1 |
| same | MODIFY | `headers: host.headers,` | `index.ts:364` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte` | MODIFY | `/** FEAT-972: host-served source endpoints — supplied by the embedding application only (never the envelope). */` | `A2UISurface.svelte:47` | 1 |
| same | MODIFY | `const resolved = sources;` | `A2UISurface.svelte:148` | 1 |
| same | MODIFY | `hosts,` occurs twice (`:41` prop destructure, `:160`). Edit the one directly after `surface: { baseUrl: config.apiBaseUrl, surfaceId: persistedSurfaceId, shareToken, headers: getAuthHeaders },` (`:159`) | `A2UISurface.svelte:160` | 2 (context) |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts` | MODIFY | `describe('fetchHostSource', () => {` | `fetch.test.ts:267` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.test.ts` | MODIFY | `const HOSTS = { default: { baseUrl: 'https://host.example/api', headers: () => ({ Authorization: 'Bearer t' }) } };` (plus the literals at `:475-476`, `:487`, `:543-544`, `:695`) | `index.test.ts:440` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.linked.test.ts` | MODIFY | `reportbuilder: { baseUrl: 'https://rb.example/api', headers: () => ({ Authorization: 'Bearer h' }) },` | `A2UISurface.linked.test.ts:379` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/host-types.test-d.ts` | MODIFY | `void missing;` | `host-types.test-d.ts:28` | 1 |
| `wiki/outputs/a2ui-linked-surfaces.md` | MODIFY | ``The renderer holds a map from identifier to `{baseUrl, headers}` supplied by the embedding application (the`` | `a2ui-linked-surfaces.md:84` | 1 |
| `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` | MODIFY | ``- **`hosts` map, from the embedding application only.** `Record<hostId, {baseUrl, headers: () => HeadersInit}>` `` | `a2ui-dashboard-widget-renderer-guide.md:588` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Svelte 5 runes only; TypeScript strict; match the surrounding formatting (no prettier/eslint step).
- Warnings use the lane's existing `console.warn("a2ui linked lane: …")` form (`linked/index.ts:468`).
- Every check in `fetchHostSource` stays **before** `opts.headers()`. A rejected source never obtains credentials.
- Tests stub `globalThis.fetch` with `vi.spyOn`, as the FEAT-972 suites do. No network.

### Known Risks / Gotchas
- **Breaking for FEAT-972 embedders.** After upgrading, a host without `allowedPrefixes` falls back to snapshots.
  Mitigations: a TypeScript compile error, one `console.warn` per dropped host id, and an upgrade note in both
  wiki pages.
- **Lane recreation refetches every source.** Replacing `hosts` restarts the whole lane, including query-slug
  sources. The docs tell embedders to pass a stable object. An inline literal that reads no reactive state does
  not re-run the effect.
- **In-place mutation is invisible.** `normalizeHosts` copies the list, so mutating the embedder's array never
  widens an existing lane. Only replacing `hosts` applies a change.
- **Prefix vs. regex.** An entry must itself pass `isSafeHostEndpoint`, so `/` (allow-all) is impossible by
  construction. The match uses `entry + '/'` so that `/reports` never admits `/reportsX`.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none |

---

## Decisions

```yaml
schema_version: 1
document_id: linked-fetch-tech-debt
entries:
  - id: host-allow-list-fail-closed
    statement: A renderer host configuration admits only endpoint paths under its own non-empty allowedPrefixes list; a host without a usable list is not configured and its host sources stay on their snapshot.
    relation: requires
    about: [server]
    targets: ["file:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts", "file:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts"]
    contradicts: []
    supersedes: []
    rationale: The renderer POSTs with the viewer's credentials on open and on every refresh; without a per-host allow-list a surface author can aim that request at any same-host path, including a mutating one (issue:12d0dd90b529). Complements FEAT-972's host-endpoint-is-a-path, which keeps addresses out of the envelope.
    rejected_alternatives: ["an optional allow-list that admits every safe endpoint when absent", "documentation only (host endpoints must be read-only)", "a predicate allowEndpoint callback"]
```

## Decision Waivers

## Worktree Strategy

- **Isolation**: one feature worktree, `feat-FEAT-1004-linked-fetch-tech-debt`, off `origin/dev`.
- **Module dependency graph**: M2 → M1 (same function `fetchHostSource` and same `fetch.test.ts`); M3 → M1 (its
  new test lives in `A2UISurface.linked.test.ts`, whose `HOSTS` fixture M1 updates, and needs host configs that
  declare `allowedPrefixes`). M4 has no edge. After M1, M2 and M3 can run concurrently. M4 can run at any time.
- **Shared files**: `linked/fetch.ts` and `linked/fetch.test.ts` (M1, M2); `A2UISurface.linked.test.ts` (M1
  fixture, M3 new test).
- **Exclusive resources**: none (no lockfile, no generated types, no catalog artifact).
- **Cross-feature dependencies**: none. FEAT-972 is merged (`completed_at` 2026-12-05). The sibling fix
  `fixgroup-df1fd460df18` (TASK-6258) changed only `fetchSource` at `fetch.ts:68-71` and is already on `dev`.

---

## Consequences

<!-- decision-audit: input_digest=sha256:ef1a2e0838ffda8bb96bbacf9943ad2a33ffa167c58ac5fce1945531b2ed0038 evaluation_digest=sha256:1000c34b5f460015490854dd61aae25f0865b10d8176e2322a7005a3a6f83cfe rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, outputs, server
- Unmapped tags: linked-surfaces, renderer, security
- Targets resolved: 2/2
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "outputs",
      "server"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "linked-surfaces",
      "renderer",
      "security"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:1000c34b5f460015490854dd61aae25f0865b10d8176e2322a7005a3a6f83cfe",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:ef1a2e0838ffda8bb96bbacf9943ad2a33ffa167c58ac5fce1945531b2ed0038",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:dc8b15a57a4641103e49483606d7945da20746dca8687679db8f306aa4e0a4fc",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Allow-list default when an embedder declares none — *Resolved 2026-12-10 (Jesus Lara, `/sdd-fix`)*:
      fail-closed. `allowedPrefixes` is required; a missing or empty list leaves the host unconfigured (snapshot-only).
- [x] Track `hosts` or document set-at-mount (issue:87f2e4362ea6 item 1) — *Resolved*: track it. Replacing the
      object recreates the lane (§2).
- [x] Row-cap semantics (item 2) — *Resolved*: keep the first `DEFAULT_MAX_FETCH_ROWS` rows plus one warning, which
      matches `pytransform.py:111-113`.
- [x] Remove the `res.url` check (item 3) — *Resolved*: keep it, with a comment. FEAT-972 §2 step 3 mandates it.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document — spec authored by `/sdd-fix` from ledger issues
> issue:12d0dd90b529 and issue:87f2e4362ea6)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-linked-surfaces.md` — update: the `host_endpoint` section (`:84` onward) gains
    `allowedPrefixes`, the fail-closed rule, reactive `hosts`, the 5000-row cap, the read-only/POST-safe requirement
    and the FEAT-972 upgrade note.
  - `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` — update: §8b's `hosts` map bullet (`:588`) and
    "Check before any credential is obtained" bullet gain the allow-list step. The "Response" bullet gains the row cap.
- **API modules**: none (TypeScript only)

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | Jesus Lara (via /sdd-fix) | Initial spec from fixgroup:57b675295db9 (issue:12d0dd90b529, issue:87f2e4362ea6) |
