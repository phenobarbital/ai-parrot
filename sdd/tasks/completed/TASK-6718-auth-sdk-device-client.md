# TASK-6718: Shared C2 PKCE device client and lifecycle controller

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6709, TASK-6711, TASK-6715
**Assigned-to**: unassigned

---

## Context

Implements module M5 of the approved specification. Shared C2 PKCE device client and lifecycle controller contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M5 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses FEAT-1137 device-client/provider tests from Navigator; navigator-auth endpoints verified in §6. Does NOT Exist createDeviceProvider (query: rg createDeviceProvider packages/ai-parrot-server/ui/src) · est. ~540 LOC for M5 total (task owns the subset below).

- Recover device-client, provider and tests from Navigator 22ae438dc including PR2660 resilience; remove TROC constants.
- Form encoded credential-less PKCE, strict fixed verification URLs and enabled Azure/ADFS enum.
- Implement delayed polling, deadline, backoff, single-flight refresh, cancellation and credential cleanup; consent/callback upstream.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.ts` | CREATE | Port navigator-auth device HTTP exchange and verification link |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts` | CREATE | Shared C2 controller and standalone adapter |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.test.ts` | CREATE | PKCE, API and federated link tests |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.test.ts` | CREATE | Timer and generation lifecycle |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import type { ResolvedAuthConfig, DeviceProfile } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { AuthProvider, ResolvedAuthConfig, DeviceProfile } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { DevicePairing, DeviceTokens } from "./device-client";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { createPkce, requestDeviceCode, pollDeviceToken, refreshDeviceToken, revokeDeviceToken, deviceVerificationUrl } from "./device-client";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.test.ts`; existing platform/dependency or repository import; recheck source on implementation.
- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.test.ts`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `sdd/state/FEAT-1067/findings/F006-navigator-auth-device-contract.md:1` — upstream device routes and release capabilities. Verified line: `---`.
- `sdd/state/FEAT-1067/findings/F010-federated-device-sso.md:1` — FEAT-117 Azure/ADFS continuation. Verified line: `---`.

### Does NOT Exist

- The M5 remainder is absent on reviewed base: createDeviceProvider (query: rg createDeviceProvider packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.test.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.test.ts",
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
1. Recover device-client, provider and tests from Navigator 22ae438dc including PR2660 resilience; remove TROC constants. — this implements the bounded contract in §2 and M5.
2. Form encoded credential-less PKCE, strict fixed verification URLs and enabled Azure/ADFS enum. — this implements the bounded contract in §2 and M5.
3. Implement delayed polling, deadline, backoff, single-flight refresh, cancellation and credential cleanup; consent/callback upstream. — this implements the bounded contract in §2 and M5.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.ts` (CREATE)
```ts
import type { ResolvedAuthConfig, DeviceProfile } from "./types";
export interface DevicePairing { deviceCode: string; userCode: string; verificationUriComplete: string | null; expiresAt: number; intervalMs: number; }
export interface DeviceTokens { accessToken: string; refreshToken: string | null; expiresAt: number; }
export type DevicePoll = { kind: "tokens"; tokens: DeviceTokens } | { kind: "pending" | "slow_down" | "denied" | "expired" } | { kind: "failed"; reason: "network" | "config" | "unexpected" };
export declare function createPkce(): Promise<{ verifier: string; challenge: string }>;
export declare function requestDeviceCode(config: ResolvedAuthConfig, profile: DeviceProfile, challenge: string, signal: AbortSignal): Promise<DevicePairing>;
export declare function pollDeviceToken(config: ResolvedAuthConfig, profile: DeviceProfile, pairing: DevicePairing, verifier: string, signal: AbortSignal): Promise<DevicePoll>;
export declare function refreshDeviceToken(config: ResolvedAuthConfig, profile: DeviceProfile, refreshToken: string, signal: AbortSignal): Promise<DeviceTokens>;
export declare function revokeDeviceToken(config: ResolvedAuthConfig, profile: DeviceProfile, token: string, hint: "refresh_token" | "access_token"): Promise<boolean>;
export declare function deviceVerificationUrl(config: ResolvedAuthConfig, pairing: DevicePairing, method: "device" | "azure" | "adfs"): string;
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: Port navigator-auth device HTTP exchange and verification link. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts` (CREATE)
```ts
import type { AuthProvider, ResolvedAuthConfig, DeviceProfile } from "./types";
import type { DevicePairing, DeviceTokens } from "./device-client";
import { createPkce, requestDeviceCode, pollDeviceToken, refreshDeviceToken, revokeDeviceToken, deviceVerificationUrl } from "./device-client";
export interface DeviceController {
  start(method: "device" | "azure" | "adfs", onPairing: (pairing: DevicePairing, url: string) => void, signal: AbortSignal): Promise<DeviceTokens>;
  refresh(): Promise<DeviceTokens>; current(): DeviceTokens | null; cancel(): void; signOut(): Promise<void>;
}
export declare function createDeviceController(config: ResolvedAuthConfig, profile: DeviceProfile): DeviceController;
export declare function createDeviceProvider(config: ResolvedAuthConfig, profile: DeviceProfile): AuthProvider;
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: Shared C2 controller and standalone adapter. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("Device client", () => {
  it("PKCE S256 and configured public profile", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("validates pairing token response and protocol status", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("generic and Azure ADFS link fixed origin with public code only", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("transient network redirects cancellation errors sanitized", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("refresh omitted replacement and revoke behavior", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: PKCE, API and federated link tests. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("Device provider", () => {
  it("one poll interval margin and slow_down bounded deadline", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("cancel and generation fence discard late tokens", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("single flight refresh rotation invalid grant expiry", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("denial and signout revoke clear memory", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: Timer and generation lifecycle. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.ts` — complete port navigator-auth device http exchange and verification link, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts` — complete shared c2 controller and standalone adapter, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.test.ts` — complete pkce, api and federated link tests, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.test.ts` — complete timer and generation lifecycle, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC8 bounded polling/refresh/revoke/cleanup with generation fences.
- [ ] AC9 provider-specific verification URI same pending device and no token relay.
- [ ] AC10 safe sanitized errors.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/auth-sdk/device-client.test.ts src/lib/auth-sdk/device-provider.test.ts`

## Test Specification

- AC8 bounded polling/refresh/revoke/cleanup with generation fences.
- AC9 provider-specific verification URI same pending device and no token relay.
- AC10 safe sanitized errors.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6718
- Feature: standalone-html-auth-sdk
- Implementation SHA: 4bbff141903bcf433ef8f6d9c0ffc59ec6ba09f4
- Closed at (UTC): 2026-12-21T23:34:25+00:00
- Fix commits: 6bf3f631b39a358d057d65a9eba8992ed7899e58

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| open_for_6719 | Renewal before expiry is not scheduled by the provider; ready() must renew expired credentials when core integrates the device provider. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 507s · Tokens: n/a |
| validation_note | Task-tier receipt covers the delivered code, before the review fix. Merge tier vitest 11/11; FAIL only for the two e2e scenarios TASK-6723 creates. |
