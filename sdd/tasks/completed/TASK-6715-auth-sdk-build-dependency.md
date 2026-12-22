# TASK-6715: Versioned IIFE build, navigator-auth floor and wheel packaging

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6712
**Assigned-to**: unassigned

---

## Context

Implements module M4 of the approved specification. Versioned IIFE build, navigator-auth floor and wheel packaging contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M4 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Vite build, dist/* wheel data, startup helper verified: packages/ai-parrot-server/src/parrot/server/ui/serving.py:98. Does NOT Exist setup_auth_sdk (query: rg setup_auth_sdk packages/ai-parrot-server/src) · est. ~180 LOC for M4 total (task owns the subset below).

- Use existing Vite/pnpm build and flat dist/* wheel data; classic script must be standalone.
- Preserve SPA/AgentTalk sibling outputs, no shared venv sync and no new deps.
- Validate upstream version release and run pnpm build before wheel test; record exact version and bundle.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/vite.auth.config.ts` | CREATE | Build standalone classic script |
| `packages/ai-parrot-server/ui/package.json` | MODIFY | Append SDK build to existing SPA and any sibling SDK builds |
| `packages/ai-parrot/pyproject.toml` | MODIFY | Raise dependency to release floor |
| `uv.lock` | MODIFY | Regenerate lock with uv after raising existing floor |
| `packages/ai-parrot-server/tests/test_wheel_layout.py` | MODIFY | Add test for installed wheel containing dist/parrot-auth.js |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import { defineConfig } from "vite";` — `packages/ai-parrot-server/ui/vite.auth.config.ts`; existing platform/dependency or repository import; recheck source on implementation.
- `import path from "node:path";` — `packages/ai-parrot-server/ui/vite.auth.config.ts`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/vite.config.ts:48` — existing Vite config. Verified line: `export default defineConfig(({ mode }) => {`.
- `packages/ai-parrot-server/pyproject.toml:151` — dist/* data glob. Verified line: `"parrot.server.ui" = ["dist/*", "dist/ui/assets/*"]`.
- `packages/ai-parrot/pyproject.toml:116` — navigator-auth existing dependency. Verified line: `"navigator-auth>=0.28.8",`.
- `packages/ai-parrot-server/tests/test_wheel_layout.py:57` — TestWheelContainsAdminUI. Verified line: `class TestWheelContainsAdminUI:`.
- `packages/ai-parrot-server/ui/package.json:12` — existing edit anchor `"build": "pnpm generate && vite build",`. Exact full-line occurrence count 1.
- `packages/ai-parrot/pyproject.toml:116` — existing edit anchor `"navigator-auth>=0.28.8",`. Exact full-line occurrence count 1.
- `uv.lock:9950` — existing edit anchor `name = "navigator-auth"`. Exact full-line occurrence count 1.
- `packages/ai-parrot-server/tests/test_wheel_layout.py:72` — existing edit anchor `def test_dist_index_present(self, satellite_wheel_namelist):`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M4 remainder is absent on reviewed base: setup_auth_sdk (query: rg setup_auth_sdk packages/ai-parrot-server/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/vite.auth.config.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/package.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "uv.lock",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_wheel_layout.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/tests/test_wheel_layout.py#TestWheelContainsAdminUI.test_dist_index_present"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Use existing Vite/pnpm build and flat dist/* wheel data; classic script must be standalone. — this implements the bounded contract in §2 and M4.
2. Preserve SPA/AgentTalk sibling outputs, no shared venv sync and no new deps. — this implements the bounded contract in §2 and M4.
3. Validate upstream version release and run pnpm build before wheel test; record exact version and bundle. — this implements the bounded contract in §2 and M4.

### `packages/ai-parrot-server/ui/vite.auth.config.ts` (CREATE)
```ts
import { defineConfig } from "vite";
import path from "node:path";
// FILL IN: follow existing vite.config.ts path resolution; entry src/lib/auth-sdk/entry.ts,
// IIFE global ParrotAuthBundle, output dist/parrot-auth.js, emptyOutDir:false; no split JS/CSS chunks.
export default defineConfig({ /* FILL IN: exact build layout from §2/M4 */ });
```
**Why this shape**: Build standalone classic script. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### `packages/ai-parrot-server/ui/package.json` (MODIFY)
Anchor: `"build": "pnpm generate && vite build",` — `packages/ai-parrot-server/ui/package.json:12`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```text
// FILL IN: add a build:auth script for vite build --config vite.auth.config.ts;
// append pnpm build:auth to the existing build script without removing generate, SPA or FEAT-1068 commands.
```
**Why this shape**: Append SDK build to existing SPA and any sibling SDK builds. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### `packages/ai-parrot/pyproject.toml` (MODIFY)
Anchor: `"navigator-auth>=0.28.8",` — `packages/ai-parrot/pyproject.toml:116`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```toml
"navigator-auth>=0.29.6",
// FILL IN: verify resolved compatible released version includes FEAT-117 and refresh/CORS/consent fixes.
```
**Why this shape**: Raise dependency to release floor. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### `uv.lock` (MODIFY)
Anchor: `name = "navigator-auth"` — `uv.lock:9950`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```text
# FILL IN: regenerate with uv lock from main supported dependency environment (no uv sync in worktree); do not hand-edit hashes or registry metadata.
// Verify actual navigator-auth resolved release, keep unrelated packages stable.
```
**Why this shape**: Regenerate lock with uv after raising existing floor. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### `packages/ai-parrot-server/tests/test_wheel_layout.py` (MODIFY)
Anchor: `def test_dist_index_present(self, satellite_wheel_namelist):` — `packages/ai-parrot-server/tests/test_wheel_layout.py:72`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```python
@pytest.mark.wheel_build
def test_auth_sdk_asset_present(self, satellite_wheel_namelist):
    assert "parrot/server/ui/dist/parrot-auth.js" in satellite_wheel_namelist
# FILL IN: place in TestWheelContainsAdminUI; fixture already builds wheel from server package.
```
**Why this shape**: Add test for installed wheel containing dist/parrot-auth.js. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/vite.auth.config.ts` — complete build standalone classic script, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/ui/package.json` — complete append sdk build to existing spa and any sibling sdk builds, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot/pyproject.toml` — complete raise dependency to release floor, bounded by the criteria below; verify fresh anchors.
- [ ] `uv.lock` — complete regenerate lock with uv after raising existing floor, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/tests/test_wheel_layout.py` — complete add test for installed wheel containing dist/parrot-auth.js, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC6 built bundle and package data accepted in real wheel.
- [ ] AC7 navigator-auth supports required APIs, lock reflects compatible released version.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_wheel_layout.py::TestWheelContainsAdminUI::test_auth_sdk_asset_present -q`

## Test Specification

- AC6 built bundle and package data accepted in real wheel.
- AC7 navigator-auth supports required APIs, lock reflects compatible released version.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6715
- Feature: standalone-html-auth-sdk
- Implementation SHA: 6d654d0d6ba63f3ca51f2d5f2b0553e3363826af
- Closed at (UTC): 2026-12-21T23:21:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier | all existing pytest targets pass; FAIL only for the two e2e scenarios TASK-6723 creates |
| release_record | navigator-auth resolved 0.29.8 in uv.lock; dist/parrot-auth.js 81.07 kB |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 301s · Tokens: n/a |
