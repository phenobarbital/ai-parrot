# TASK-6709: Shared auth configuration and BasicAuth/MFA protocol

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements module M1 of the approved specification. Shared auth configuration and BasicAuth/MFA protocol contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M1 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses AuthStore verified: packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:70; upstream C1 typed code at da4afef6a; fetch. Does NOT Exist auth SDK password client (query: rg loginWithPassword packages/ai-parrot-server/ui/src) · est. ~360 LOC for M1 total (task owns the subset below).

- Recover typed C1 login-client and tests from Navigator da4afef6a; port protocol and preserve status mapping.
- Implement config defaults and trusted origin validation per §2; no TROC constants.
- Keep C1 fully functional without device config, make fetch auth transport injectable for fixture tests.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts` | CREATE | Shared typed config, provider and protocol contracts |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` | CREATE | Validate and merge trusted public/script/explicit options |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.ts` | CREATE | Port password and MFA transport (Navigator FEAT-1130) |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts` | CREATE | Validate precedence and fail closed |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.test.ts` | CREATE | C1 contract and refusal/regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import type { AuthOptions, ResolvedAuthConfig, PublicAuthConfig } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { LoginTransport, LoginOutcome, MfaChallenge } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts`; existing platform/dependency or repository import; recheck source on implementation.
- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.test.ts`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/package.json:33` — axios declared; fetch/Web Crypto platform. Verified line: `"axios": "^1.16.1",`.
- `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84` — existing BasicAuth login and final envelope. Verified line: `async login(username: string, password: string): Promise<{ success: boolean; error?: string }> {`.
- `sdd/state/FEAT-1067/findings/F005-upstream-history.md:17` — C1 recovery provenance. Verified line: `## Citations`.
- `sdd/state/FEAT-1067/findings/F006-navigator-auth-device-contract.md:1` — upstream MFA contract. Verified line: `---`.

### Does NOT Exist

- The M1 remainder is absent on reviewed base: auth SDK password client (query: rg loginWithPassword packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.test.ts",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts#AuthStore.login"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Recover typed C1 login-client and tests from Navigator da4afef6a; port protocol and preserve status mapping. — this implements the bounded contract in §2 and M1.
2. Implement config defaults and trusted origin validation per §2; no TROC constants. — this implements the bounded contract in §2 and M1.
3. Keep C1 fully functional without device config, make fetch auth transport injectable for fixture tests. — this implements the bounded contract in §2 and M1.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts` (CREATE)
```ts
export type AuthMethod = "basic" | "device" | "azure" | "adfs";
export interface DeviceProfile { clientId: string; scope: string; }
export interface PublicAuthConfig { methods: AuthMethod[]; loginBase: string | null; standaloneDevice: DeviceProfile | null; nativeDevice: DeviceProfile | null; }
export interface AuthOptions { apiBase?: string; authBase?: string; loginBase?: string; agentApiBase?: string; agent?: string; methods?: AuthMethod[]; method?: AuthMethod; deviceClientId?: string; deviceScope?: string; parentOrigin?: string; }
export interface ResolvedAuthConfig { apiBase: string; authBase: string; loginBase: string; agentApiBase: string; agent: string | null; methods: AuthMethod[]; method: AuthMethod | null; standaloneDevice: DeviceProfile | null; nativeDevice: DeviceProfile | null; parentOrigin: string | null; }
export interface AuthCredentials { token: string; token_type: "Bearer"; expires_at: number | null; api_base: string; agent: { name: string | null; api_base: string }; source: "parent" | "standalone"; }
export interface AgentOptions { agent?: string; session_id?: string; output_mode?: string; }
export interface MfaChallenge { challenge: string; providers: string[]; preferred: string | null; expiresAt: number; }
export type LoginOutcome = { kind: "session"; envelope: Record<string, unknown>; token: string; expiresAt: number | null } | { kind: "mfa"; challenge: MfaChallenge } | { kind: "refused"; reason: string };
export interface LoginTransport { base: string; credentials: "omit" | "include"; fetchImpl?: typeof fetch; signal?: AbortSignal; }
export type AuthPanelAction = { kind: "select"; method: AuthMethod } | { kind: "password"; username: string; password: string } | { kind: "verify"; provider: string; code: string } | { kind: "resend" | "cancel" | "signOut" | "newCode" };
export type AuthPanelState = { kind: "choose"; methods: AuthMethod[] } | { kind: "password"; message?: string } | { kind: "mfa"; challenge: MfaChallenge; message?: string } | { kind: "pair"; userCode: string; verificationUrl: string; expiresAt: number; message?: string } | { kind: "signedIn" | "waiting" | "error"; message?: string };
export interface AuthPanel { render(state: AuthPanelState): void; destroy(): void; }
export interface ProviderContext { method: AuthMethod; signal: AbortSignal; render(state: AuthPanelState): void; publish(token: string, expiresAt: number | null): void; }
export interface AuthProvider { start(context: ProviderContext): Promise<void>; handle(action: AuthPanelAction): Promise<void>; reauthenticate(context: ProviderContext): Promise<void>; cancel(): void; signOut(): Promise<void>; }
// FILL IN: define safe error reasons without circular runtime imports. ParrotAuthApi belongs to M2 entry.ts.
```
**Why this shape**: Shared typed config, provider and protocol contracts. Preserve the exact contract in §2 and M1; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` (CREATE)
```ts
import type { AuthOptions, ResolvedAuthConfig, PublicAuthConfig } from "./types";
export declare function resolveAuthConfig(options: AuthOptions, defaults?: PublicAuthConfig): ResolvedAuthConfig;
export declare function fetchPublicAuthConfig(apiBase: string, signal?: AbortSignal): Promise<PublicAuthConfig | null>;
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: Validate and merge trusted public/script/explicit options. Preserve the exact contract in §2 and M1; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.ts` (CREATE)
```ts
import type { LoginTransport, LoginOutcome, MfaChallenge } from "./types";
export declare function loginWithPassword(transport: LoginTransport, username: string, password: string): Promise<LoginOutcome>;
export declare function verifyMfa(transport: LoginTransport, challenge: MfaChallenge, provider: string, code: string): Promise<LoginOutcome>;
export declare function resendMfaCode(transport: LoginTransport, challenge: MfaChallenge): Promise<LoginOutcome>;
export declare function logoutPassword(transport: LoginTransport, token: string): Promise<boolean>;
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: Port password and MFA transport (Navigator FEAT-1130). Preserve the exact contract in §2 and M1; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("Auth config", () => {
  it("validates HTTPS/loopback and rejects scheme userinfo query fragment", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("explicit options override configured script defaults", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("intersects enabled methods and disables incomplete C2", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("public discovery omits cookies and bearer", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: Validate precedence and fail closed. Preserve the exact contract in §2 and M1; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("Password client", () => {
  it("posts BasicAuth JSON with correct header and credentials", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("distinguishes MFA challenge from ordinary 401", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("verifies only offered live TOTP email backup factors", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("resend never extends original expiry", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("sanitizes malformed failures redirects cancellation and logout", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: C1 contract and refusal/regression coverage. Preserve the exact contract in §2 and M1; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts` — complete shared typed config, provider and protocol contracts, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` — complete validate and merge trusted public/script/explicit options, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.ts` — complete port password and mfa transport (navigator feat-1130), bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts` — complete validate precedence and fail closed, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.test.ts` — complete c1 contract and refusal/regression coverage, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC1 C1-only valid configuration works and invalid origins/configurations are rejected.
- [ ] AC2 Login success requires valid token; MFA challenge/resend/verify and refusals/cancel are typed; no secret logging.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/auth-sdk/config.test.ts src/lib/auth-sdk/password-client.test.ts`

## Test Specification

- AC1 C1-only valid configuration works and invalid origins/configurations are rejected.
- AC2 Login success requires valid token; MFA challenge/resend/verify and refusals/cancel are typed; no secret logging.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note

Done. Delivered by the native `haiku` seat (execution `36175917…`, attempt 3, commit `46accd7987`).

- **Merged by hand** (`91ae57ccd7`) with the owner's approval: the engine could not release the recovery hold
  (`issue:34acc928a2ab`). There is therefore no engine review or validation receipt for this task, and the hold for
  attempt `1e8808bc…` is still on disk.
- **Review fixes** (`ace7b7d90a`): explicit `deviceScope` now applies to the advertised client; login, verify and resend
  time out after 15 s. Model feedback NOT recorded (attempt not registered in this engine).
- **Validation** on `ace7b7d90a`: the task's vitest command, 11/11 passed; `tsc --noEmit` reports no error under
  `src/lib/auth-sdk/` (the project has errors elsewhere). No Python files, so no lint pass applies.
- **Deferred**: `issue:8cf786499a94` (no timeout on public config discovery; MFA envelope may have an empty username —
  relevant to TASK-6713).
