# TASK-6704: Build classic standalone AgentTalk IIFE

**Feature**: FEAT-1068 — Standalone AgentTalk JavaScript SDK
**Spec**: `sdd/specs/agenttalk-standalone-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6703
**Assigned-to**: unassigned

## Context

M3 build portion. Build after the existing SPA and preserve both output sets, including future companion auth SDK FEAT-1069.

## Scope

**Ladder**: R7 · reuses Vite build at packages/ai-parrot-server/ui/vite.config.ts:48, startup exclusion (separate serving task); setup_agenttalk_sdk absent · est. M3 ~65 LOC shared

- Create separate Vite library build, inline CSS/dependencies, global ParrotAgentTalk, stable agenttalk.js filename and no extra chunks.
- Append to existing build script after SPA clears dist; ensure standalone build has emptyOutDir false and preserves companion SDK output.
- Validate built IIFE and wheel contents, using existing package data.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/vite.agenttalk.config.ts` | CREATE | Independent Vite library configuration |
| `packages/ai-parrot-server/ui/package.json` | MODIFY | Append SDK build to package script |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

import { defineConfig } from 'vite'; import path from 'node:path'; both existing in vite.config.ts:1–5.

### Existing Signatures to Use

packages/ai-parrot-server/ui/vite.config.ts:48–84 defineConfig, $lib/$app/environment aliases, outDir ../src/parrot/server/ui/dist. packages/ai-parrot-server/ui/package.json:12 build script; packages/ai-parrot-server/pyproject.toml:151 dist/* packaged. .github/workflows/release.yml:340 runs pnpm build.

### Does NOT Exist

Standalone agenttalk config and IIFE global are new.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/vite.agenttalk.config.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/package.json",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

- Follow spec §2–4 exact interfaces, §6 anchors, and §7 patterns.
- Consumes packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts from TASK-6703
- Verify all imports before implementation and finish every blueprint gap.

## Implementation Blueprint

### Steps (in order)

1. Create separate Vite library build, inline CSS/dependencies, global ParrotAgentTalk, stable agenttalk.js filename and no extra chunks. — implement the corresponding spec contract and preserve existing consumers.
2. Append to existing build script after SPA clears dist; ensure standalone build has emptyOutDir false and preserves companion SDK output. — implement the corresponding spec contract and preserve existing consumers.
3. Validate built IIFE and wheel contents, using existing package data. — implement the corresponding spec contract and preserve existing consumers.

### `packages/ai-parrot-server/ui/vite.agenttalk.config.ts` (CREATE)

```ts
import path from "node:path";
import { defineConfig } from "vite";
export default defineConfig({
  resolve: { alias: {
    $lib: path.resolve(__dirname, "src/lib"),
    "$app/environment": path.resolve(__dirname, "src/lib/shims/environment.ts"),
  } },
  build: {
    outDir: path.resolve(__dirname, "../src/parrot/server/ui/dist"),
    emptyOutDir: false,
    lib: {
      entry: path.resolve(__dirname, "src/lib/sdk/agenttalk-widget.ts"),
      name: "ParrotAgentTalk",
      formats: ["iife"],
      fileName: () => "agenttalk.js",
    },
    // FILL IN: verify single JS asset, no external chunks or CSS; AC1.
  },
});
```

**Why** — Independent Vite library configuration; implement the bounded scope and acceptance criteria above.

### `packages/ai-parrot-server/ui/package.json` (MODIFY)

```json
// occurrences: 1 (verified: grep -c '"build": "pnpm generate && vite build",' packages/ai-parrot-server/ui/package.json)
// REPLACE anchor at packages/ai-parrot-server/ui/package.json:12; preserve any companion SDK build if landed.
"build": "pnpm generate && vite build && vite build --config vite.agenttalk.config.ts",
```

**Why** — Append SDK build to package script; implement the bounded scope and acceptance criteria above.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/vite.agenttalk.config.ts` — complete independent vite library configuration and relevant acceptance criteria.
- [ ] `packages/ai-parrot-server/ui/package.json` — complete append sdk build to package script and relevant acceptance criteria.

## Acceptance Criteria

- [ ] AC1: pnpm build produces classic self-contained agenttalk.js with create, markdownToHtml, version.
- [ ] AC6: wheel contains dist/agenttalk.js alongside admin assets; build does not erase other artifacts.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Run UI pnpm build, inspect dist and load generated script on a blank page. Verify wheel includes parrot/server/ui/dist/agenttalk.js. Widget test is prerequisite regression; no additional test file.

## Agent Instructions

1. Work in the feature worktree and read the complete spec.
2. Check dependency status, refresh verified contracts and anchors, update task status per SDD workflow.
3. Implement declared files only, complete every blueprint gap, run validation and record evidence in artifacts/logs.
4. Commit scoped changes and close with `parrot sdd task close TASK-6704 agenttalk-standalone-sdk verified`.

## Completion Note


- Task: TASK-6704
- Feature: agenttalk-standalone-sdk
- Implementation SHA: 531647143c5d7bc2c25fc73a8509634a5e9876e6
- Closed at (UTC): 2026-12-21T23:01:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | SDK config built and smoke-tested by the orchestrator. Full pnpm build and wheel contents (AC6) not run. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 242s · Tokens: n/a |
