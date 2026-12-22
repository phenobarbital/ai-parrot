# TASK-6722: Native login device initiation and federated verification continuation

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6714, TASK-6720, TASK-6721, TASK-6719
**Assigned-to**: unassigned

---

## Context

Implements module M6 of the approved specification. Native login device initiation and federated verification continuation contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M6 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Native AuthStore, Login, existing routes and navigator-auth device consent/userinfo. Does NOT Exist native device initiation (query: rg oauth2/device_authorization packages/ai-parrot-server/ui/src) · est. ~300 LOC for M6 total (task owns the subset below).

- Separate normal initiation from verification context with fixed trusted URLs and explicit approval.
- Use C1 native cookie path or selected Azure/ADFS provider, upstream handles consent; preserve regular nextTarget.
- Transfer shared controller to AuthStore only on validated successful device login; preserve ordinary providers.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte` | CREATE | Native initiation with shared controller |
| `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts` | CREATE | Native C2 component behavior |
| `packages/ai-parrot-server/ui/src/pages/Login.svelte` | MODIFY | Verification mode and ordinary native device initiation |
| `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte` | MODIFY | Avoid duplicate device choices, retain ordinary external provider links |
| `packages/ai-parrot-server/ui/src/pages/Login.test.ts` | MODIFY | Native initiation and approval continuation regression |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts`; existing platform/dependency or repository import; recheck source on implementation.
- `import DeviceSignIn from "$lib/components/auth/DeviceSignIn.svelte";` — `packages/ai-parrot-server/ui/src/pages/Login.svelte`; dependency/new-file import specified in §3, verify export once dependency is applied.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/pages/Login.svelte:69` — handleSubmit and nextTarget. Verified line: `async function handleSubmit(event: Event) {`.
- `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte:47` — provider list. Verified line: `const providers = $derived(`.
- `packages/ai-parrot-server/ui/src/pages/Login.test.ts:10` — Login suite. Verified line: `describe("Login", () => {`.
- `packages/ai-parrot-server/ui/src/pages/Login.svelte:69` — existing edit anchor `async function handleSubmit(event: Event) {`. Exact full-line occurrence count 1.
- `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte:47` — existing edit anchor `const providers = $derived(`. Exact full-line occurrence count 1.
- `packages/ai-parrot-server/ui/src/pages/Login.test.ts:10` — existing edit anchor `describe("Login", () => {`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M6 remainder is absent on reviewed base: native device initiation (query: rg oauth2/device_authorization packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/Login.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/Login.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/pages/Login.svelte#handleSubmit"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Separate normal initiation from verification context with fixed trusted URLs and explicit approval. — this implements the bounded contract in §2 and M6.
2. Use C1 native cookie path or selected Azure/ADFS provider, upstream handles consent; preserve regular nextTarget. — this implements the bounded contract in §2 and M6.
3. Transfer shared controller to AuthStore only on validated successful device login; preserve ordinary providers. — this implements the bounded contract in §2 and M6.

### `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte` (CREATE)
```svelte
<script lang="ts">
  import type { ResolvedAuthConfig, DeviceProfile } from "$lib/auth-sdk/types";
  import type { DeviceTokens } from "$lib/auth-sdk/device-client";
  import { createDeviceController, type DeviceController } from "$lib/auth-sdk/device-provider";
  interface Props { config: ResolvedAuthConfig; profile: DeviceProfile; onSuccess: (tokens: DeviceTokens, controller: DeviceController) => Promise<void>; onCancel: () => void; }
  let { config, profile, onSuccess, onCancel }: Props = $props();
  // FILL IN: owned controller, distinct enabled methods, pairing code/link, status/cancel/new code; transfer controller only after validated success, destroy otherwise.
</script>
<!-- FILL IN: existing Svelte/shadcn button/label primitives; no new auth protocol. -->
```
**Why this shape**: Native initiation with shared controller. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("DeviceSignIn", () => {
  it("shows only enabled device Azure ADFS options", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("opens validated verification link and handoff controller on success", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("cancel or unmount discards stale pairing", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: Native C2 component behavior. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/pages/Login.svelte` (MODIFY)
Anchor: `async function handleSubmit(event: Event) {` — `packages/ai-parrot-server/ui/src/pages/Login.svelte:69`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```svelte
import DeviceSignIn from "$lib/components/auth/DeviceSignIn.svelte";
// DeviceApproval and parseDeviceApproval/approvalUrl exact signatures in M6.
// FILL IN: parse single valid user_code and optional enabled enum, reject duplicates/open redirect; approval tab does not initiate a second pair.
// On local BasicAuth/MFA success continue fixed upstream /oauth2/device; ADFS/Azure fixed federated login link, normal nextTarget separate.
// Native initiation when configured adopts verified device session from shared controller.
```
**Why this shape**: Verification mode and ordinary native device initiation. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte` (MODIFY)
Anchor: `const providers = $derived(` — `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte:47`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```svelte
// FILL IN: render existing normal provider links/passkey control in ordinary native login; avoid duplicate C2 controls during verification context; device method availability from trusted config.
```
**Why this shape**: Avoid duplicate device choices, retain ordinary external provider links. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/pages/Login.test.ts` (MODIFY)
Anchor: `describe("Login", () => {` — `packages/ai-parrot-server/ui/src/pages/Login.test.ts:10`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
// FILL IN: valid public user_code + enabled provider, duplicate/malformed/refused, no open redirect, no recursive pairing;
// generic C2 initiation, native BasicAuth/MFA cookie continuation, ADFS/Azure fixed URI, passkey/normal login regression.
```
**Why this shape**: Native initiation and approval continuation regression. Preserve the exact contract in §2 and M6; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte` — complete native initiation with shared controller, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts` — complete native c2 component behavior, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/pages/Login.svelte` — complete verification mode and ordinary native device initiation, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte` — complete avoid duplicate device choices, retain ordinary external provider links, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/pages/Login.test.ts` — complete native initiation and approval continuation regression, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC9 ADFS/Azure explicit options and same published pending code, disabled provider unavailable.
- [ ] AC11 native initiation and verification safe, cookie fallback and no recursion.
- [ ] AC5 existing native/SSO/passkey unaffected.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/pages/Login.test.ts src/lib/components/auth/DeviceSignIn.test.ts src/lib/components/auth/PasskeySignIn.test.ts`

## Test Specification

- AC9 ADFS/Azure explicit options and same published pending code, disabled provider unavailable.
- AC11 native initiation and verification safe, cookie fallback and no recursion.
- AC5 existing native/SSO/passkey unaffected.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6722
- Feature: standalone-html-auth-sdk
- Implementation SHA: 7c2a8a0409ff40a99c4e3d1b399b80970991e0a3
- Closed at (UTC): 2026-12-22T00:09:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| behaviour_note | Unverified: live navigator-auth consent and provider round trip. Plain tsc cannot resolve the two named exports of Login.svelte used by Login.test.ts (TS2614). |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 284s · Tokens: n/a |
| validation_note | Task tier green. Merge tier vitest passes; FAIL only for the two e2e scenarios TASK-6723 creates. Full UI suite 854 passed. |
