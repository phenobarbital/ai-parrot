# TASK-6308: Cap host-source rows at `DEFAULT_MAX_FETCH_ROWS`; document the `res.url` check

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

Spec §2 Overview "Row cap" and "`res.url` check", §3 Module 2. issue:87f2e4362ea6 item 2: `fetchHostSource`
returns whatever array the host sends, unlike every other fetch lane, which is bounded by `max_fetch_rows` (5000). A
misbehaving host can push an unbounded array into the data model. Item 3 (nit) called the `res.url` origin check
redundant with `redirect: 'error'`. The spec keeps the check (FEAT-972 §2 step 3 mandates it) and adds a comment
saying why.

---

## Scope

**Ladder**: R6 · reuses `DEFAULT_MAX_FETCH_ROWS` (`linked/fetch.ts:14`) and the truncation semantics of
`pytransform.py:111-113` · est. 6 LOC

- In `fetchHostSource`, after parsing `{rows}`, return at most `DEFAULT_MAX_FETCH_ROWS` rows. Keep the first ones, in
  order, and emit exactly one `console.warn` naming the source and both counts when it truncates.
- Add a comment above the `res.url` origin check explaining why it stays. Do not change the check.
- Add two tests to `describe('fetchHostSource')`.

**NOT in scope**: the allow-list (TASK-6307, already merged into the feature branch before you start); a
`maxFetchRows` option on `fetchHostSource` or the lane (spec §1 Deferred); surfacing truncation in the source status
(Deferred); `fetchSource` / `fetchSourceData` (unchanged).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts` | MODIFY | row cap + warn at the end of `fetchHostSource`; comment above the `res.url` check |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts` | MODIFY | two cap tests |

---

## Codebase Contract (Anti-Hallucination)

Paths relative to `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/`. Line numbers are as of
`dev@cbde8d14f5`. TASK-6307 inserts ~17 lines above them in `fetch.ts`, so locate by the quoted text, not the number.

### Verified Imports
```ts
// No new import. DEFAULT_MAX_FETCH_ROWS is defined in the same file:
export const DEFAULT_MAX_FETCH_ROWS = 5000;   // verified: linked/fetch.ts:14
```

### Existing Signatures to Use
```ts
// linked/fetch.ts — tail of fetchHostSource (pre-TASK-6307 lines)
  if (res.url && new URL(res.url).origin !== base.origin) throw new HostEndpointRejected(src.endpoint); // :173
  if (res.status === 404) throw new SourceUnavailable(src.name);                                        // :174
  if (res.status === 204) return [];                                                                    // :175
  if (!res.ok) throw new Error(`host source '${src.name}' request failed (${res.status})`);             // :176
  const body = (await res.json()) as { rows?: unknown };                                                 // :177 (also :116 in fetchSourceData)
  return Array.isArray(body?.rows) ? (body.rows as Row[]) : [];                                          // :178 (also :117)
// After TASK-6307, fetchHostSource's opts carry `allowedPrefixes: readonly string[]` (required) and the test file
//   defines `const ALLOW = ['/reports'];` inside describe('fetchHostSource').
// packages/ai-parrot/src/parrot/outputs/a2ui/linked/pytransform.py:111-113 — parity reference:
//   if len(out) > max_rows: logger.warning("python transformer %r produced %d rows; capped at %d", ...); out = out.head(max_rows)
```

### Does NOT Exist
- ~~`opts.maxFetchRows` on `fetchHostSource`~~ / ~~`LinkedLaneOptions.maxFetchRows`~~ — do not add (spec §1 Deferred).
- ~~a `truncated` flag on `SourceUpdate`~~ — not part of this feature.
- ~~a `logger`~~ — use `console.warn` in the `a2ui linked lane: …` form (`linked/index.ts:468`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts#fetchHostSource",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts#DEFAULT_MAX_FETCH_ROWS"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Cap the **raw** rows returned by `fetchHostSource`. The transform runs afterwards in the lane, which matches how
  QuerySource lanes cap the fetch before transforming.
- Truncate by keeping the first N in order (`slice(0, N)`). Never sort, never sample.
- Responses with ≤ 5000 rows are returned as-is, with no warn.
- Do not touch the `res.url` check's logic. Only add the comment.

---

## Implementation Blueprint

Paths relative to `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/`.

### Steps (in order)
1. Add the comment above the `res.url` check — *why*: resolves issue item 3 by recording why it stays.
2. Replace the final `return` of `fetchHostSource` with the capped version — *why*: issue item 2, spec AC6.
3. Add the two tests after the `fetchHostSource 204 and 404` test — *why*: AC6 both ways.

### `linked/fetch.ts` (MODIFY) — `res.url` comment
```ts
// occurrences: 1 (verified: grep -c 'if (res.url && new URL(res.url).origin !== base.origin) throw new HostEndpointRejected(src.endpoint);' linked/fetch.ts)
// BEFORE — insert above that line:
  // Defence in depth (FEAT-972 §2 step 3, kept by FEAT-1004): `redirect: 'error'` already refuses a redirect, but a
  // platform, polyfill or test double that does not honour it must still never have another origin's body read.
```

### `linked/fetch.ts` (MODIFY) — row cap
```ts
// occurrences: 1 (verified: grep -c "if (!res.ok) throw new Error(\`host source '\${src.name}' request failed (\${res.status})\`);" linked/fetch.ts)
// The two lines BELOW it are not unique on their own (`const body = …` and the `rows` return also appear at :116-117
//   in fetchSourceData), so anchor on the `!res.ok` line and REPLACE the two lines that follow it:
  const body = (await res.json()) as { rows?: unknown };
  const rows = Array.isArray(body?.rows) ? (body.rows as Row[]) : [];
  if (rows.length > DEFAULT_MAX_FETCH_ROWS) {
    console.warn(
      `a2ui linked lane: host source '${src.name}' returned ${rows.length} rows; capped at ${DEFAULT_MAX_FETCH_ROWS}`,
    );
    return rows.slice(0, DEFAULT_MAX_FETCH_ROWS);
  }
  return rows;
```
**Why**: same limit and same "first N plus a warning" semantics as the Python lane (`pytransform.py:111-113`). The
warning names the source so an embedder can find the misbehaving endpoint.

### `linked/fetch.test.ts` (MODIFY)
```ts
// occurrences: 1 (verified: grep -c "  it('fetchHostSource 204 and 404', async () => {" linked/fetch.test.ts)
// AFTER — insert directly after that test's closing `});` (still inside describe('fetchHostSource')):
  it('caps host rows at DEFAULT_MAX_FETCH_ROWS', async () => {
    // FILL IN: rows = Array.from({ length: 5001 }, (_, i) => ({ i })); fetch mocked to {rows};
    //   warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    //   result = await fetchHostSource(hostSource(), {}, { baseUrl: BASE, headers: () => ({}), allowedPrefixes: ALLOW });
    //   expect length 5000, result[0].i === 0, result[4999].i === 4999; warn called once with a message containing
    //   'entity:sales', '5001' and '5000' — bounded by AC6
  });
  it('host rows at or under the cap are untouched', async () => {
    // FILL IN: 5000 rows → toEqual the input, warn not called — bounded by AC6
  });
```
Import `DEFAULT_MAX_FETCH_ROWS` from `./fetch` in the test only if you assert against the constant. It is already
exported (`fetch.ts:14`). Add it to the existing import list at the top of the file.

### FILL IN checklist
- [ ] two test bodies; bounded by AC6

---

## Acceptance Criteria

- [ ] Spec AC6: > 5000 host rows → the first 5000 in order plus one `console.warn` naming the source and both counts;
      ≤ 5000 → untouched, no warn.
- [ ] Spec AC7: the `res.url` check is unchanged, with the comment; the existing `host final URL origin checked`
      test passes.
- [ ] No new public symbol, no new option.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_runtime.py -q`

(A skip — no `pnpm` / `ui/node_modules` — is NOT a pass.)

---

## Test Specification

Two `it` stubs in the blueprint above.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug linked-fetch-tech-debt --feature-id FEAT-1004`).
2. TASK-6307 must be `done` in `sdd/tasks/index/linked-fetch-tech-debt.json`; re-run each `grep -c` above first.
3. Set this task `in-progress` and commit only the index; implement; run the Validation Commands; commit only the
   two listed files; close with the close script and fill the Completion Note.

---

## Completion Note


- Task: TASK-6308
- Feature: linked-fetch-tech-debt
- Implementation SHA: 24dc9e1e9ae7cb39329b92cd8c5833a42328163e
- Closed at (UTC): 2026-12-10T00:35:11+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 109.1s · Tokens: 361648/3512 |
| validation_note | Merge-tier validation was fully cached (issue:1043e31925da); the 5 wrappers were run by hand on 24dc9e1e9a: 5 passed, 0 skipped. |
