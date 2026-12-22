# TASK-6711: Standalone core, trusted parent protocol and C1 provider

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6709, TASK-6710
**Assigned-to**: unassigned

---

## Context

Implements module M2 of the approved specification. Standalone core, trusted parent protocol and C1 provider contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M2 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Source FEAT-1129/1130/1135 core HTTP/panel; browser DOM, Axios. Does NOT Exist ParrotAuth (query: rg ParrotAuth packages/ai-parrot-server/ui/src) · est. ~850 LOC for M2 total (task owns the subset below).

- Recover FEAT-1129 parent/core and FEAT-1130 password provider, adapt to validated caller configuration.
- Reject untrusted/opaque parent and unsolicited token; terminal opted-in denial; no arbitrary postMessage target.
- One generation per active session; cancellation and stale responses cannot publish credentials.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/protocol.ts` | CREATE | Parent v1 protocol constants, typed validated reply |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/errors.ts` | CREATE | Safe public error types |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts` | CREATE | C1 lifecycle adapter |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts` | CREATE | One active authentication generation and parent handshake |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts` | CREATE | Core behavior with fake fetch/parent |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import type { AuthProvider, LoginTransport } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { loginWithPassword, verifyMfa, resendMfaCode, logoutPassword } from "./password-client";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { AuthCredentials, AuthMethod, ResolvedAuthConfig } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { mountAuthPanel } from "./panel";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { createPasswordProvider } from "./password-provider";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { TrocAuthError } from "./errors";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `sdd/state/FEAT-1067/findings/F009-embedded-html-context.md:1` — parent reference and context. Verified line: `---`.

### Does NOT Exist

- The M2 remainder is absent on reviewed base: ParrotAuth (query: rg ParrotAuth packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/protocol.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/errors.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Recover FEAT-1129 parent/core and FEAT-1130 password provider, adapt to validated caller configuration. — this implements the bounded contract in §2 and M2.
2. Reject untrusted/opaque parent and unsolicited token; terminal opted-in denial; no arbitrary postMessage target. — this implements the bounded contract in §2 and M2.
3. One generation per active session; cancellation and stale responses cannot publish credentials. — this implements the bounded contract in §2 and M2.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/protocol.ts` (CREATE)
```ts
export const AUTH_REQUEST = "navigator:auth:token:request";
export const AUTH_TOKEN = "navigator:auth:token";
export const AUTH_DENIED = "navigator:auth:token:denied";
export const QUERY_NOT_FOUND = "navigator:query:not-found";
export const AUTH_BOOT_GLOBAL = "__TROC_AUTH_BOOT__";
export const AUTH_PROTOCOL_VERSION = 1;
// FILL IN: recover upstream type contracts; core must enforce explicit origin, source, nonce, v1, allowed resource bases.
```
**Why this shape**: Parent v1 protocol constants, typed validated reply. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/errors.ts` (CREATE)
```ts
export class TrocAuthError extends Error {
  constructor(public readonly code: string, message: string) { super(message); }
}
export class ApiError extends Error {
  constructor(message: string, public readonly code: string, public readonly status?: number, public readonly raw?: unknown) { super(message); }
}
// FILL IN: implement sanitized diagnostics and upstream-compatible error codes; no raw request config or credentials.
```
**Why this shape**: Safe public error types. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts` (CREATE)
```ts
import type { AuthProvider, LoginTransport } from "./types";
import { loginWithPassword, verifyMfa, resendMfaCode, logoutPassword } from "./password-client";
export declare function createPasswordProvider(transport: LoginTransport): AuthProvider;
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: C1 lifecycle adapter. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts` (CREATE)
```ts
import type { AuthCredentials, AuthMethod, ResolvedAuthConfig } from "./types";
import { mountAuthPanel } from "./panel";
import { createPasswordProvider } from "./password-provider";
import { TrocAuthError } from "./errors";
export interface AuthCore {
  ready(): Promise<AuthCredentials>; refresh(): Promise<AuthCredentials>;
  selectMethod(method: AuthMethod): Promise<void>; signOut(): Promise<void>;
  current(): AuthCredentials | null; allowedOrigins(): readonly string[];
}
export declare function createAuthCore(config: ResolvedAuthConfig): AuthCore;
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: One active authentication generation and parent handshake. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("Auth core", () => {
  it("ready single-flight and selected C1 lifecycle", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("cancel and old generation cannot publish token", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("trusted parent exact origin source nonce and v1", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("denial timeout and untrusted parent behavior", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("logout clears and reauthenticate waits", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: Core behavior with fake fetch/parent. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/protocol.ts` — complete parent v1 protocol constants, typed validated reply, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/errors.ts` — complete safe public error types, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts` — complete c1 lifecycle adapter, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts` — complete one active authentication generation and parent handshake, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts` — complete core behavior with fake fetch/parent, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC3 trusted parent only; denied/opaque cases behave as spec.
- [ ] AC1/AC4 single flight C1 ready, refresh, signOut and safe typed errors.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/auth-sdk/core.test.ts`

## Test Specification

- AC3 trusted parent only; denied/opaque cases behave as spec.
- AC1/AC4 single flight C1 ready, refresh, signOut and safe typed errors.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6711
- Feature: standalone-html-auth-sdk
- Implementation SHA: 73425af07426b676b31d0d4ec56ac500098d7e6b
- Closed at (UTC): 2026-12-21T23:03:46+00:00
- Fix commits: cf7c2ec6a02fc7031425be81c8104fd3c3551253

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 525s · Tokens: n/a |
| validation_note | Task-tier green receipt covers the delivered code, before the review fix. Final HEAD 083a4fe1: merge tier vitest 23/23, outcome FAIL only for pytest targets that TASK-6715/6723 have yet to create; 53 auth/Login tests run by the reviewer. |
