# TASK-6720: Native Device Flow token adoption and session lifecycle

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6713, TASK-6718
**Assigned-to**: unassigned

---

## Context

Implements module M6 of the approved specification. Native Device Flow token adoption and session lifecycle contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M6 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Native AuthStore, Login, existing routes and navigator-auth device consent/userinfo. Does NOT Exist native device initiation (query: rg oauth2/device_authorization packages/ai-parrot-server/ui/src) · est. ~300 LOC for M6 total (task owns the subset below).

- Keep normal localStorage token/session interop; never persist refresh token or pairing state.
- Validate native device bearer with userinfo and configured client profile, no claims-to-admin promotion.
- Transfer controller into AuthStore across navigation; clear on logout, storage replacement, auth failure or expiry.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts` | MODIFY | Adopt validated native bearer, retain controller and cleanup |
| `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts` | MODIFY | Native device session lifecycle tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import type { DeviceTokens } from "$lib/auth-sdk/device-client";` — `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { DeviceController } from "$lib/auth-sdk/device-provider";` — `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { ResolvedAuthConfig, DeviceProfile } from "$lib/auth-sdk/types";` — `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:64` — AuthStore final envelope and logout/handle401. Verified line: `typeof this.user?.auth_method === "string" ? (this.user.auth_method as string) : null,`.
- `packages/ai-parrot-server/ui/src/lib/config.ts:73` — native keys. Verified line: `tokenStorageKey: "ai_parrot_token",`.
- `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts:8` — existing suite. Verified line: `describe("AuthStore", () => {`.
- `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84` — existing edit anchor `async login(username: string, password: string): Promise<{ success: boolean; error?: string }> {`. Exact full-line occurrence count 1.
- `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts:8` — existing edit anchor `describe("AuthStore", () => {`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M6 remainder is absent on reviewed base: native device initiation (query: rg oauth2/device_authorization packages/ai-parrot-server/ui/src)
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
    "sym:packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts#AuthStore._storeLoginEnvelope",
    "sym:packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts#AuthStore.logout",
    "sym:packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts#AuthStore.handle401",
    "sym:packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts#AuthStore.login"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Keep normal localStorage token/session interop; never persist refresh token or pairing state. — this implements the bounded contract in §2 and M6.
2. Validate native device bearer with userinfo and configured client profile, no claims-to-admin promotion. — this implements the bounded contract in §2 and M6.
3. Transfer controller into AuthStore across navigation; clear on logout, storage replacement, auth failure or expiry. — this implements the bounded contract in §2 and M6.

### `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts` (MODIFY)
Anchor: `async login(username: string, password: string): Promise<{ success: boolean; error?: string }> {` — `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
import type { DeviceTokens } from "$lib/auth-sdk/device-client";
import type { DeviceController } from "$lib/auth-sdk/device-provider";
import type { ResolvedAuthConfig, DeviceProfile } from "$lib/auth-sdk/types";
// Inside AuthStore:
// adoptDeviceSession(tokens: DeviceTokens, controller: DeviceController, config: ResolvedAuthConfig, profile: DeviceProfile): Promise<NativeLoginResult>
// ensureAccessToken(): Promise<string | null>
// FILL IN: fetch trusted /oauth2/userinfo with bearer, verify sub, use _storeLoginEnvelope with device marker/expiry; memory-only refresh.
// Fence stale session, cancel on replacement/auth failure, revoke available tokens on logout, preserve normal BasicAuth/passkey and reload access token expiry.
```
**Why this shape**: Adopt validated native bearer, retain controller and cleanup. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts` (MODIFY)
Anchor: `describe("AuthStore", () => {` — `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts:8`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
// FILL IN: userinfo validation, store only access token and verified envelope, proactive single-flight renewal,
// missing refresh on reload re-pair on expiry, revoke on logout, cancelled or superseded session cannot write token; ordinary login still passes.
```
**Why this shape**: Native device session lifecycle tests. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts` — complete adopt validated native bearer, retain controller and cleanup, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts` — complete native device session lifecycle tests, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC11 userinfo-validated device envelope and lifecycle correct.
- [ ] AC5 existing passkey/basic/logout behavior remains.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/stores/auth.test.ts`

## Test Specification

- AC11 userinfo-validated device envelope and lifecycle correct.
- AC5 existing passkey/basic/logout behavior remains.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6720
- Feature: standalone-html-auth-sdk
- Implementation SHA: 2745ba4d2a376e6fc71a54f3f1ac17400cc39eb9
- Closed at (UTC): 2026-12-21T23:51:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 199s · Tokens: n/a |
| validation_note | Task tier green. Merge tier vitest passes; FAIL only for the two e2e scenarios TASK-6723 creates. |
