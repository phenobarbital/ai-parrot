# TASK-6714: Native login MFA form and preserved redirect

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6713, TASK-6709
**Assigned-to**: unassigned

---

## Context

Implements module M3 of the approved specification. Native login MFA form and preserved redirect contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M3 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Login and AuthStore verified: packages/ai-parrot-server/ui/src/pages/Login.svelte:69, packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84. Does NOT Exist native MFA verify client (query: rg /auth/mfa/verify packages/ai-parrot-server/ui/src) · est. ~220 LOC for M3 total (task owns the subset below).

- Reuse Svelte 5 existing shadcn primitives and form routing; no standalone panel runtime import.
- Add MFA step only for challenge, offered factors only, email resend retains deadline.
- Preserve ordinary sign-in, passkey/SSO and regular validated next path.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/auth/MfaStep.svelte` | CREATE | Accessible native MFA controls |
| `packages/ai-parrot-server/ui/src/pages/Login.svelte` | MODIFY | Add MFA state and native submit/cancel handling |
| `packages/ai-parrot-server/ui/src/pages/Login.test.ts` | MODIFY | Native MFA and next route regression |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import MfaStep from "$lib/components/auth/MfaStep.svelte";` — `packages/ai-parrot-server/ui/src/pages/Login.svelte`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { MfaChallenge } from "$lib/auth-sdk/types";` — `packages/ai-parrot-server/ui/src/pages/Login.svelte`; dependency/new-file import specified in §3, verify export once dependency is applied.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/pages/Login.svelte:12` — verified Svelte, axios, PasskeySignIn, shadcn imports. Verified line: `import { onMount } from "svelte";`.
- `packages/ai-parrot-server/ui/src/pages/Login.svelte:69` — handleSubmit. Verified line: `async function handleSubmit(event: Event) {`.
- `packages/ai-parrot-server/ui/src/pages/Login.test.ts:10` — Login suite. Verified line: `describe("Login", () => {`.
- `packages/ai-parrot-server/ui/src/pages/Login.svelte:69` — existing edit anchor `async function handleSubmit(event: Event) {`. Exact full-line occurrence count 1.
- `packages/ai-parrot-server/ui/src/pages/Login.test.ts:10` — existing edit anchor `describe("Login", () => {`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M3 remainder is absent on reviewed base: native MFA verify client (query: rg /auth/mfa/verify packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/auth/MfaStep.svelte",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/Login.svelte",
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
1. Reuse Svelte 5 existing shadcn primitives and form routing; no standalone panel runtime import. — this implements the bounded contract in §2 and M3.
2. Add MFA step only for challenge, offered factors only, email resend retains deadline. — this implements the bounded contract in §2 and M3.
3. Preserve ordinary sign-in, passkey/SSO and regular validated next path. — this implements the bounded contract in §2 and M3.

### `packages/ai-parrot-server/ui/src/lib/components/auth/MfaStep.svelte` (CREATE)
```svelte
<script lang="ts">
  import type { MfaChallenge } from "$lib/auth-sdk/types";
  import { Button } from "$lib/ui/internal/shadcn/ui/button/index.js";
  import { Input } from "$lib/ui/internal/shadcn/ui/input/index.js";
  import { Label } from "$lib/ui/internal/shadcn/ui/label/index.js";
  interface Props { challenge: MfaChallenge; busy: boolean; error: string; onVerify: (provider: string, code: string) => void; onResend: () => void; onCancel: () => void; }
  let { challenge, busy, error, onVerify, onResend, onCancel }: Props = $props();
  // FILL IN: state for offered provider/code, validation, expiry, focus and input clearing.
</script>
<!-- FILL IN: accessible form, offered factors, resend email only, alert and cancellation controls. -->
```
**Why this shape**: Accessible native MFA controls. Preserve the exact contract in §2 and M3; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/pages/Login.svelte` (MODIFY)
Anchor: `async function handleSubmit(event: Event) {` — `packages/ai-parrot-server/ui/src/pages/Login.svelte:69`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```svelte
import MfaStep from "$lib/components/auth/MfaStep.svelte";
import type { MfaChallenge } from "$lib/auth-sdk/types";
// FILL IN: add $state challenge, branch handleSubmit to show MfaStep, forward completeMfa/resendMfa.
// Preserve nextTarget, PasskeySignIn and ordinary provider discovery/links; clear challenge on navigation/expiry.
```
**Why this shape**: Add MFA state and native submit/cancel handling. Preserve the exact contract in §2 and M3; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/pages/Login.test.ts` (MODIFY)
Anchor: `describe("Login", () => {` — `packages/ai-parrot-server/ui/src/pages/Login.test.ts:10`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```ts
// FILL IN: fixture mocks for typed BasicAuth outcome; verify password form -> offered challenge -> final success and original next path.
// Assert cancelled/expired MFA clears inputs; preserve passkey/provider tests and discovery failure fallback.
```
**Why this shape**: Native MFA and next route regression. Preserve the exact contract in §2 and M3; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/components/auth/MfaStep.svelte` — complete accessible native mfa controls, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/pages/Login.svelte` — complete add mfa state and native submit/cancel handling, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/pages/Login.test.ts` — complete native mfa and next route regression, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC2 native login MFA controls work on correct challenge and cancel/expiry.
- [ ] AC5 existing login and passkey tests pass.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/pages/Login.test.ts src/lib/components/auth/PasskeySignIn.test.ts`

## Test Specification

- AC2 native login MFA controls work on correct challenge and cancel/expiry.
- AC5 existing login and passkey tests pass.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6714
- Feature: standalone-html-auth-sdk
- Implementation SHA: 666df73561b64743d405f4c3e14f1fe42a53e4b9
- Closed at (UTC): 2026-12-21T23:03:48+00:00
- Fix commits: 083a4fe10ccbdd9be5e1275c45f1dbde9faa3f8c

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 404s · Tokens: n/a |
| validation_note | Task-tier green receipt covers the delivered code, before the review fix. Final HEAD 083a4fe1: merge tier vitest 23/23, outcome FAIL only for pytest targets that TASK-6715/6723 have yet to create; 53 auth/Login tests run by the reviewer. |
