# TASK-6719: Integrate Device Flow, ADFS and Azure alongside C1

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6712, TASK-6718, TASK-6710
**Assigned-to**: unassigned

---

## Context

Implements module M5 of the approved specification. Integrate Device Flow, ADFS and Azure alongside C1 contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M5 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses FEAT-1137 device-client/provider tests from Navigator; navigator-auth endpoints verified in §6. Does NOT Exist createDeviceProvider (query: rg createDeviceProvider packages/ai-parrot-server/ui/src) · est. ~540 LOC for M5 total (task owns the subset below).

- Add three C2 choices (generic, Azure, ADFS) to same C1 chooser and one device controller.
- Preserve global API/data attributes and parent opt-in trust, do not overwrite C1 registration.
- Render code, verified link and explicit recovery; method changes cancel and revoke previous selected provider.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` | MODIFY | Enable configured C2 methods and profile validation |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts` | MODIFY | Finalize existing method and panel state contracts |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts` | MODIFY | Register both provider choices and switch safely |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts` | MODIFY | Wire C2-enabled config into stable public SDK |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts` | MODIFY | Render user code, link and three device choices |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css` | MODIFY | Accessible pairing code style |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts` | MODIFY | C1/C2 coexistence and method-switch regression |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts` | MODIFY | Configured SSO choices and device panel tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import { createDeviceProvider } from "./device-provider";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/api/http.ts:113` — existing safe transport conventions. Verified line: `function registerInterceptors(instance: AxiosInstance): void {`.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` — planned dependency output; verify its fresh symbol/anchor before making this edit.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts` — planned dependency output; verify its fresh symbol/anchor before making this edit.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts` — planned dependency output; verify its fresh symbol/anchor before making this edit.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts` — planned dependency output; verify its fresh symbol/anchor before making this edit.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts` — planned dependency output; verify its fresh symbol/anchor before making this edit.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css` — planned dependency output; verify its fresh symbol/anchor before making this edit.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts` — planned dependency output; verify its fresh symbol/anchor before making this edit.
- `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts` — planned dependency output; verify its fresh symbol/anchor before making this edit.

### Does NOT Exist

- The M5 remainder is absent on reviewed base: createDeviceProvider (query: rg createDeviceProvider packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts",
      "action": "MODIFY"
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
1. Add three C2 choices (generic, Azure, ADFS) to same C1 chooser and one device controller. — this implements the bounded contract in §2 and M5.
2. Preserve global API/data attributes and parent opt-in trust, do not overwrite C1 registration. — this implements the bounded contract in §2 and M5.
3. Render code, verified link and explicit recovery; method changes cancel and revoke previous selected provider. — this implements the bounded contract in §2 and M5.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` (MODIFY)
Dependency-created file; planned anchor `export declare function resolveAuthConfig(options: AuthOptions, defaults?: PublicAuthConfig): ResolvedAuthConfig;`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```ts
// FILL IN: resolve permitted basic/device/azure/adfs against configured server availability and profile; leave C1-only default working.
```
**Why this shape**: Enable configured C2 methods and profile validation. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts` (MODIFY)
Dependency-created file; planned anchor `export type AuthMethod = "basic" | "device" | "azure" | "adfs";`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```ts
// FILL IN: keep §2 and M2 AuthMethod, AuthPanelState and provider contracts; no new public method names.
```
**Why this shape**: Finalize existing method and panel state contracts. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts` (MODIFY)
Dependency-created file; planned anchor `export declare function createAuthCore(config: ResolvedAuthConfig): AuthCore;`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```ts
import { createDeviceProvider } from "./device-provider";
// FILL IN: select C1 vs one C2 provider with selected enum, call cancel/signOut old provider, clear stale grants; keep trusted parent logic and alias contract.
```
**Why this shape**: Register both provider choices and switch safely. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts` (MODIFY)
Dependency-created file; planned anchor `export declare function installParrotAuth(root: Window, script: HTMLScriptElement | null): ParrotAuthApi;`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```ts
// FILL IN: keep ParrotAuth/TrocAuth same object; allow all explicitly enabled methods and configured profiles, preserve configure locking and ready semantics.
```
**Why this shape**: Wire C2-enabled config into stable public SDK. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts` (MODIFY)
Dependency-created file; planned anchor `export declare function mountAuthPanel(document: Document, onAction: (action: AuthPanelAction) => void): AuthPanel;`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```ts
// FILL IN: render pair state with safe textContent and validated HTTPS link rel=noopener noreferrer target=_blank;
// expose waiting/denial/new code/cancel and cleanup; keep C1 forms.
```
**Why this shape**: Render user code, link and three device choices. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css` (MODIFY)
Dependency-created file; planned anchor `:host {`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```css
/* FILL IN: scoped code, link, status and compact responsive layout; retain C1 focus and style isolation. */
```
**Why this shape**: Accessible pairing code style. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts` (MODIFY)
Dependency-created file; planned anchor `describe("Auth core", () => {`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```ts
// FILL IN: add tests C1 remains enabled when C2 configured; cancel active pairing on switch and discard stale success; no concurrent provider attempts.
```
**Why this shape**: C1/C2 coexistence and method-switch regression. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts` (MODIFY)
Dependency-created file; planned anchor `describe("Auth panel", () => {`. Expected one matching definition; re-run grep after dependency lands, correct the blueprint if moved. No current source existed at reservation time.
```ts
// FILL IN: add assertions disabled provider hidden, code/link safe, status/new code/cancel, C1 available after device pairing.
```
**Why this shape**: Configured SSO choices and device panel tests. Preserve the exact contract in §2 and M5; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` — complete enable configured c2 methods and profile validation, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts` — complete finalize existing method and panel state contracts, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts` — complete register both provider choices and switch safely, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts` — complete wire c2-enabled config into stable public sdk, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts` — complete render user code, link and three device choices, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css` — complete accessible pairing code style, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts` — complete c1/c2 coexistence and method-switch regression, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts` — complete configured sso choices and device panel tests, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC1 both providers coexist; basic-only config still works.
- [ ] AC8/AC9 generic and configured federated options complete same polling lifecycle.
- [ ] AC3 no credential handoff to arbitrary frame.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/auth-sdk/core.test.ts src/lib/auth-sdk/panel.test.ts`

## Test Specification

- AC1 both providers coexist; basic-only config still works.
- AC8/AC9 generic and configured federated options complete same polling lifecycle.
- AC3 no credential handoff to arbitrary frame.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6719
- Feature: standalone-html-auth-sdk
- Implementation SHA: 3492014bf2be492cfa61229bf2d254793e9a4fa2
- Closed at (UTC): 2026-12-21T23:43:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| scope_note | entry.ts now fetches the public config when the page states no methods or no device client; without it server-configured device sign-in could not be enabled. Renewal before expiry is on demand (30 s margin), not timer-driven. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 326s · Tokens: n/a |
| validation_note | Merge tier vitest passes; FAIL only for the two e2e scenarios TASK-6723 creates. 103 auth/Login/store tests run by the reviewer; bundle 93.82 kB smoked in jsdom. |
