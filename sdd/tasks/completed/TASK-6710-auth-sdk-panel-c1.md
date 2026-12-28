# TASK-6710: Accessible standalone C1 authentication panel

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6709
**Assigned-to**: unassigned

---

## Context

Implements module M2 of the approved specification. Accessible standalone C1 authentication panel contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M2 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Source FEAT-1129/1130/1135 core HTTP/panel; browser DOM, Axios. Does NOT Exist ParrotAuth (query: rg ParrotAuth packages/ai-parrot-server/ui/src) · est. ~850 LOC for M2 total (task owns the subset below).

- Port C1 panel from da4afef6a and reuse its accessibility tests.
- Render chooser with only supplied enabled methods; wire password/MFA/cancel/signOut through AuthPanelAction.
- Use safe textContent, isolated styles, no token publication.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts` | CREATE | Shadow DOM panel, method selector and C1 forms |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css` | CREATE | Scoped keyboard accessible styling |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts` | CREATE | Panel behavior and lifecycle |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import type { AuthPanel, AuthPanelAction, AuthPanelState } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import css from "./panel.css?inline";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/vite.config.ts:48` — Vite supports inline CSS import via ?inline. Verified line: `export default defineConfig(({ mode }) => {`.

### Does NOT Exist

- The M2 remainder is absent on reviewed base: ParrotAuth (query: rg ParrotAuth packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts",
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
1. Port C1 panel from da4afef6a and reuse its accessibility tests. — this implements the bounded contract in §2 and M2.
2. Render chooser with only supplied enabled methods; wire password/MFA/cancel/signOut through AuthPanelAction. — this implements the bounded contract in §2 and M2.
3. Use safe textContent, isolated styles, no token publication. — this implements the bounded contract in §2 and M2.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts` (CREATE)
```ts
import type { AuthPanel, AuthPanelAction, AuthPanelState } from "./types";
import css from "./panel.css?inline";
export declare function mountAuthPanel(document: Document, onAction: (action: AuthPanelAction) => void): AuthPanel;
// FILL IN: construct one closed Shadow DOM root, render states, focus, key handling, remove listeners.
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: Shadow DOM panel, method selector and C1 forms. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css` (CREATE)
```css
:host {
  color-scheme: light dark;
}
/* FILL IN: port C1 panel styles and focus/alert/responsive states; no global selectors. */
```
**Why this shape**: Scoped keyboard accessible styling. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("Auth panel", () => {
  it("renders chooser and BasicAuth fields safely", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("renders offered MFA factors and emits verify/resend", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("focus and Escape restore host focus", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("destroy clears listeners and does not leak inputs", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: Panel behavior and lifecycle. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts` — complete shadow dom panel, method selector and c1 forms, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css` — complete scoped keyboard accessible styling, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts` — complete panel behavior and lifecycle, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC1/AC2 C1 panel remains usable with MFA.
- [ ] AC3 accessible embedded UI; lifecycle and secret cleanup tests pass.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/auth-sdk/panel.test.ts`

## Test Specification

- AC1/AC2 C1 panel remains usable with MFA.
- AC3 accessible embedded UI; lifecycle and secret cleanup tests pass.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6710
- Feature: standalone-html-auth-sdk
- Implementation SHA: 58d74456d4e0c0418d3347b86fe6c30cd714512e
- Closed at (UTC): 2026-12-21T22:50:26+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | vitest 19/19; FAIL only because test_auth_sdk_asset_present does not exist until TASK-6715 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 2 (delivery adopted from attempt 600a69b5) · Duration: 52s (adoption check) · Tokens: 85671 total |
