# TASK-6721: Native authenticated HTTP preflight refresh

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6720
**Assigned-to**: unassigned

---

## Context

Implements module M6 of the approved specification. Native authenticated HTTP preflight refresh contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M6 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Native AuthStore, Login, existing routes and navigator-auth device consent/userinfo. Does NOT Exist native device initiation (query: rg oauth2/device_authorization packages/ai-parrot-server/ui/src) · est. ~300 LOC for M6 total (task owns the subset below).

- Isolate high-impact shared HTTP interceptor edit; defer observable state to AuthStore.
- Preserve existing error mapping and no unsafe replay; renew only valid native device profile.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/api/http.ts` | MODIFY | Await current/renewed access token at existing request interceptor |
| `packages/ai-parrot-server/ui/src/lib/api/http.test.ts` | MODIFY | Proactive refresh and no replay regression |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- No new dependency import; reuse existing imports at declared edit sites. Verify any symbol required by the blueprint.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/api/http.ts:113` — registerInterceptors. Verified line: `function registerInterceptors(instance: AxiosInstance): void {`.
- `packages/ai-parrot-server/ui/src/lib/api/http.test.ts:11` — extractServerMessage test suite. Verified line: `describe("extractServerMessage", () => {`.
- `packages/ai-parrot-server/ui/src/lib/api/http.ts:113` — existing edit anchor `function registerInterceptors(instance: AxiosInstance): void {`. Exact full-line occurrence count 1.
- `packages/ai-parrot-server/ui/src/lib/api/http.test.ts:11` — existing edit anchor `describe("extractServerMessage", () => {`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M6 remainder is absent on reviewed base: native device initiation (query: rg oauth2/device_authorization packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/api/http.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/api/http.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/api/http.ts#registerInterceptors"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Isolate high-impact shared HTTP interceptor edit; defer observable state to AuthStore. — this implements the bounded contract in §2 and M6.
2. Preserve existing error mapping and no unsafe replay; renew only valid native device profile. — this implements the bounded contract in §2 and M6.

### `packages/ai-parrot-server/ui/src/lib/api/http.ts` (MODIFY)
Anchor: `function registerInterceptors(instance: AxiosInstance): void {` — `packages/ai-parrot-server/ui/src/lib/api/http.ts:113`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
// Inside registerInterceptors(instance: AxiosInstance) request interceptor:
// FILL IN: call await authStore.ensureAccessToken() before setting Authorization. Preserve safeRaw and policy/401 behavior,
// do not retry unsafe requests; preserve configured base and current resource API trust checks.
```
**Why this shape**: Await current/renewed access token at existing request interceptor. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/api/http.test.ts` (MODIFY)
Anchor: `describe("extractServerMessage", () => {` — `packages/ai-parrot-server/ui/src/lib/api/http.test.ts:11`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
// FILL IN: mock AuthStore.ensureAccessToken, verify single renewal before request, policy denial remains visible,
// 401 clears state once; no replay of POST/streams or attempts to attach bearer to untrusted origins.
```
**Why this shape**: Proactive refresh and no replay regression. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/api/http.ts` — complete await current/renewed access token at existing request interceptor, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/api/http.test.ts` — complete proactive refresh and no replay regression, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC10 no duplicate unsafe requests or leaks.
- [ ] AC11 proactive device refresh while existing BasicAuth calls behave correctly.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/api/http.test.ts`

## Test Specification

- AC10 no duplicate unsafe requests or leaks.
- AC11 proactive device refresh while existing BasicAuth calls behave correctly.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6721
- Feature: standalone-html-auth-sdk
- Implementation SHA: 0a91a1729870503b7cc767be29de68a9bd4b38df
- Closed at (UTC): 2026-12-22T00:00:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| behaviour_note | The bearer is now attached only to requests for the client's own origin. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 322s · Tokens: n/a |
| validation_note | Task tier green. Merge tier vitest passes; FAIL only for the two e2e scenarios TASK-6723 creates. Full UI suite 837 passed. |
