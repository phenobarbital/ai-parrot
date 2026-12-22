# TASK-6713: Native AuthStore BasicAuth and MFA outcome integration

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6709
**Assigned-to**: unassigned

---

## Context

Implements module M3 of the approved specification. Native AuthStore BasicAuth and MFA outcome integration contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M3 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Login and AuthStore verified: packages/ai-parrot-server/ui/src/pages/Login.svelte:69, packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84. Does NOT Exist native MFA verify client (query: rg /auth/mfa/verify packages/ai-parrot-server/ui/src) · est. ~220 LOC for M3 total (task owns the subset below).

- Keep NativeLoginResult success/error callers compatible and add optional MFA value.
- Move BasicAuth network call away from global 401 interceptor; use _storeLoginEnvelope only for final valid token.
- Expose completeMfa/resendMfa and test existing passkey/session interop.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts` | MODIFY | Route public login/MFA via shared client and persist final envelope |
| `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts` | MODIFY | Revise public-transport mocks; add MFA tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import { loginWithPassword, verifyMfa, resendMfaCode } from "$lib/auth-sdk/password-client";` — `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { MfaChallenge } from "$lib/auth-sdk/types";` — `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:64` — existing _storeLoginEnvelope, login, passkey and handle401. Verified line: `typeof this.user?.auth_method === "string" ? (this.user.auth_method as string) : null,`.
- `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts:8` — AuthStore test suite. Verified line: `describe("AuthStore", () => {`.
- `packages/ai-parrot-server/ui/src/lib/config.ts:50` — apiBaseUrl/apiWithCredentials/storage keys. Verified line: ``.
- `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84` — existing edit anchor `async login(username: string, password: string): Promise<{ success: boolean; error?: string }> {`. Exact full-line occurrence count 1.
- `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts:8` — existing edit anchor `describe("AuthStore", () => {`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M3 remainder is absent on reviewed base: native MFA verify client (query: rg /auth/mfa/verify packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts#AuthStore.login",
    "sym:packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts#AuthStore._storeLoginEnvelope"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Keep NativeLoginResult success/error callers compatible and add optional MFA value. — this implements the bounded contract in §2 and M3.
2. Move BasicAuth network call away from global 401 interceptor; use _storeLoginEnvelope only for final valid token. — this implements the bounded contract in §2 and M3.
3. Expose completeMfa/resendMfa and test existing passkey/session interop. — this implements the bounded contract in §2 and M3.

### `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts` (MODIFY)
Anchor: `async login(username: string, password: string): Promise<{ success: boolean; error?: string }> {` — `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
import { loginWithPassword, verifyMfa, resendMfaCode } from "$lib/auth-sdk/password-client";
import type { MfaChallenge } from "$lib/auth-sdk/types";
type NativeLoginResult = { success: true } | { success: false; error?: string; mfa?: MfaChallenge };
// Replace login's transport/return type and implement completeMfa and resendMfa inside AuthStore.
// FILL IN: shared native credentials policy, loading, challenge vs failure and _storeLoginEnvelope only on final success; preserve loginWithPasskey/logout/handle401.
```
**Why this shape**: Route public login/MFA via shared client and persist final envelope. Preserve the exact contract in §2 and M3; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts` (MODIFY)
Anchor: `describe("AuthStore", () => {` — `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts:8`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
// FILL IN: replace obsolete authenticated apiClient.post mock for BasicAuth with controlled shared password transport/fetch.
// Add assertions for mfa_required, no storage mutation on challenge, verify final envelope, resend no expiry extension and unchanged passkey/logout/handle401.
```
**Why this shape**: Revise public-transport mocks; add MFA tests. Preserve the exact contract in §2 and M3; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts` — complete route public login/mfa via shared client and persist final envelope, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts` — complete revise public-transport mocks; add mfa tests, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC2 C1 challenge cannot clear unrelated state; native final envelope persists.
- [ ] AC5 existing passkey and logout pass.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/stores/auth.test.ts`

## Test Specification

- AC2 C1 challenge cannot clear unrelated state; native final envelope persists.
- AC5 existing passkey and logout pass.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6713
- Feature: standalone-html-auth-sdk
- Implementation SHA: b7f5ebd981a3887f7c76f9c01863f7c33c0e3303
- Closed at (UTC): 2026-12-21T22:50:50+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | vitest 19/19; FAIL only because test_auth_sdk_asset_present does not exist until TASK-6715 |
| open_followup | Login.test.ts has 3 failures until TASK-6714; login page shows raw reason codes; plain-HTTP non-loopback API base is refused |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 3 (delivery adopted from attempt 074fee95) · Duration: 44s (adoption check) · Tokens: 93385 total |
