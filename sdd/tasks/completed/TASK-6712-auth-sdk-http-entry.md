# TASK-6712: Standalone HTTP compatibility API and single global SDK

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6711, TASK-6709
**Assigned-to**: unassigned

---

## Context

Implements module M2 of the approved specification. Standalone HTTP compatibility API and single global SDK contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M2 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Source FEAT-1129/1130/1135 core HTTP/panel; browser DOM, Axios. Does NOT Exist ParrotAuth (query: rg ParrotAuth packages/ai-parrot-server/ui/src) · est. ~850 LOC for M2 total (task owns the subset below).

- Port FEAT-1135 HTTP core/entry/API functions, retain original query and AgentTalk routes.
- Expose both global names on one object, configure before authenticating, data attributes from §2.
- Preserve Axios stream adapter and safe status/code/raw metadata; no automatic POST/PATCH/DELETE/stream replay.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts` | CREATE | Origin-scoped Axios HTTP contract |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts` | CREATE | Install ParrotAuth and TrocAuth aliases |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.test.ts` | CREATE | HTTP contract, streaming and API wrapper tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import axios, { type AxiosInstance } from "axios";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts`; existing platform/dependency or repository import; recheck source on implementation.
- `import type { AuthCore } from "./core";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { ApiError } from "./errors";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { AuthOptions, AuthCredentials, AgentOptions } from "./types";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import type { AxiosInstance } from "axios";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts`; existing platform/dependency or repository import; recheck source on implementation.
- `import { createAuthCore } from "./core";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { createAuthHttp } from "./http";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { TrocAuthError, ApiError } from "./errors";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts`; dependency/new-file import specified in §3, verify export once dependency is applied.
- `import { describe, it, expect, vi } from "vitest";` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.test.ts`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/package.json:33` — axios dependency. Verified line: `"axios": "^1.16.1",`.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:2905` — AgentTalk route. Verified line: `router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)`.
- `packages/ai-parrot-server/ui/src/lib/api/http.ts:113` — existing HTTP conventions. Verified line: `function registerInterceptors(instance: AxiosInstance): void {`.

### Does NOT Exist

- The M2 remainder is absent on reviewed base: ParrotAuth (query: rg ParrotAuth packages/ai-parrot-server/ui/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/http.test.ts",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.setup"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Port FEAT-1135 HTTP core/entry/API functions, retain original query and AgentTalk routes. — this implements the bounded contract in §2 and M2.
2. Expose both global names on one object, configure before authenticating, data attributes from §2. — this implements the bounded contract in §2 and M2.
3. Preserve Axios stream adapter and safe status/code/raw metadata; no automatic POST/PATCH/DELETE/stream replay. — this implements the bounded contract in §2 and M2.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts` (CREATE)
```ts
import axios, { type AxiosInstance } from "axios";
import type { AuthCore } from "./core";
import { ApiError } from "./errors";
export declare function createAuthHttp(core: AuthCore): AxiosInstance;
// FILL IN: scoped bearer injection; safe GET/HEAD retry only; preserve fetch streaming, strip request secrets.
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: Origin-scoped Axios HTTP contract. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts` (CREATE)
```ts
import type { AuthOptions, AuthCredentials, AgentOptions } from "./types";
import type { AxiosInstance } from "axios";
import { createAuthCore } from "./core";
import { createAuthHttp } from "./http";
import { TrocAuthError, ApiError } from "./errors";
export interface ParrotAuthApi {
  readonly version: string; ready(): Promise<AuthCredentials>; refresh(): Promise<AuthCredentials>;
  getAccessToken(): Promise<string>; readonly http: AxiosInstance;
  query(slug: string, params?: Record<string, unknown>): Promise<unknown>;
  agent(message: string, context?: unknown, options?: AgentOptions): Promise<unknown>;
  configure(options: AuthOptions): void; selectMethod(method: AuthMethod): Promise<void>;
  signOut(): Promise<void>; readonly TrocAuthError: typeof TrocAuthError; readonly ApiError: typeof ApiError;
}
export declare function installParrotAuth(root: Window, script: HTMLScriptElement | null): ParrotAuthApi;
// FILL IN: implement these signatures with the stated validation and cleanup; retain exports.
```
**Why this shape**: Install ParrotAuth and TrocAuth aliases. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.test.ts` (CREATE)
```ts
import { describe, it, expect, vi } from "vitest";

describe("Auth HTTP", () => {
  it("origin-scoped bearer and sanitized diagnostics", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("safe GET HEAD single retry and no unsafe retry", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("fetch streaming and policy deny retain status", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("ready agent query and path validation", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
  it("ParrotAuth TrocAuth repeated install aliases are same object", async () => {
    // FILL IN: construct controlled fixture and assert this exact contract.
  });
});
```
**Why this shape**: HTTP contract, streaming and API wrapper tests. Preserve the exact contract in §2 and M2; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts` — complete origin-scoped axios http contract, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts` — complete install parrotauth and trocauth aliases, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.test.ts` — complete http contract, streaming and api wrapper tests, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC4 legacy API and new getAccessToken work.
- [ ] AC10 approved origin injection and redaction, safe retry only.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `vitest run src/lib/auth-sdk/http.test.ts`

## Test Specification

- AC4 legacy API and new getAccessToken work.
- AC10 approved origin injection and redaction, safe retry only.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6712
- Feature: standalone-html-auth-sdk
- Implementation SHA: edc0ccd166a07e0d872509e8d6fc4d23f4b3783d
- Closed at (UTC): 2026-12-21T23:11:41+00:00
- Fix commits: bdc88f0de6cc52b72ad5d4ee713f5f760938de4b

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 302s · Tokens: n/a |
| validation_note | Task-tier green receipt covers the delivered code, before the review fix. Final HEAD bdc88f0d: merge tier vitest 7/7, outcome FAIL only for pytest targets that later tasks create; 55 auth/Login tests run by the reviewer. |
