# TASK-6705: Serve the exact public AgentTalk SDK asset

**Feature**: FEAT-1068 — Standalone AgentTalk JavaScript SDK
**Spec**: `sdd/specs/agenttalk-standalone-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

M3 serving portion. Register the asset independently of SPA or admin toggle; build is not needed to test a synthetic dist fixture.

## Scope

**Ladder**: R7 · reuses startup auth exclusion at packages/ai-parrot-server/src/parrot/server/ui/serving.py:98 and Vite existing dist packaging · est. M3 ~65 LOC shared

- Insert independent setup_agenttalk_sdk directly before setup_admin_ui without altering the latter; check dist/agenttalk.js exists, log missing and skip route.
- Register fixed GET/HEAD /sdk/agenttalk/v1/agenttalk.js with web.FileResponse, JS MIME, no-cache/revalidation, nosniff, exact startup auth exclusion.
- Test synthetic asset, no admin UI/index requirement, missing asset, MIME, caching, HEAD and exclusions; protected chat API remains protected.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/server/ui/serving.py` | MODIFY | Add independent mount function |
| `packages/ai-parrot-server/tests/test_agenttalk_sdk_serving.py` | CREATE | Asset/public auth tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

from aiohttp import web; from pathlib import Path; navconfig logging logger already in serving.py:19–23. pytest and aiohttp test utilities follow existing test_admin_ui_serving.py.

### Existing Signatures to Use

packages/ai-parrot-server/src/parrot/server/ui/serving.py:51 _dist_dir() -> Path; :98 async def _register_auth_exclusions_on_startup(app: web.Application, patterns: list[str]) -> None; :232 def setup_admin_ui(...), :279 admin flag; :337 startup callback.

### Does NOT Exist

setup_agenttalk_sdk is new; exact SDK route is absent.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/server/ui/serving.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_agenttalk_sdk_serving.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_dist_dir",
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_register_auth_exclusions_on_startup",
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#setup_admin_ui"
  ]
}
```

## Implementation Notes

- Follow spec §2–4 exact interfaces, §6 anchors, and §7 patterns.
- Independent asset mount using synthetic dist fixture; no prerequisite file.
- Verify all imports before implementation and finish every blueprint gap.

## Implementation Blueprint

### Steps (in order)

1. Insert independent setup_agenttalk_sdk directly before setup_admin_ui without altering the latter; check dist/agenttalk.js exists, log missing and skip route. — implement the corresponding spec contract and preserve existing consumers.
2. Register fixed GET/HEAD /sdk/agenttalk/v1/agenttalk.js with web.FileResponse, JS MIME, no-cache/revalidation, nosniff, exact startup auth exclusion. — implement the corresponding spec contract and preserve existing consumers.
3. Test synthetic asset, no admin UI/index requirement, missing asset, MIME, caching, HEAD and exclusions; protected chat API remains protected. — implement the corresponding spec contract and preserve existing consumers.

### `packages/ai-parrot-server/src/parrot/server/ui/serving.py` (MODIFY)

```py
# occurrences: 1 (verified: grep -c 'def setup_admin_ui(' packages/ai-parrot-server/src/parrot/server/ui/serving.py)
# BEFORE — insert above def setup_admin_ui( (verified: packages/ai-parrot-server/src/parrot/server/ui/serving.py:232)
def setup_agenttalk_sdk(app: web.Application) -> bool:
    """Register the exact public SDK asset if packaged; report whether mounted."""
    asset = _dist_dir() / "agenttalk.js"
    route = "/sdk/agenttalk/v1/agenttalk.js"
    if not asset.is_file():
        logger.info("AgentTalk SDK asset not found at %s; skipping mount", asset)
        return False

    async def serve_sdk(request: web.Request) -> web.FileResponse:
        """Serve the versioned classic JavaScript bundle."""
        # FILL IN: FileResponse with explicit JavaScript MIME, cache and nosniff.
        return web.FileResponse(asset)

    app.router.add_get(route, serve_sdk)
    app.on_startup.append(lambda app: _register_auth_exclusions_on_startup(app, [route]))
    return True
```

**Why** — Add independent mount function; implement the bounded scope and acceptance criteria above.

### `packages/ai-parrot-server/tests/test_agenttalk_sdk_serving.py` (CREATE)

```py
"""Regression coverage for independent AgentTalk SDK serving."""
import pytest
from aiohttp import web
from parrot.server.ui import serving

@pytest.mark.asyncio
async def test_sdk_asset_without_admin_ui(tmp_path, monkeypatch):
    """The SDK mount works with only its packaged JavaScript present."""
    monkeypatch.setattr(serving, "_dist_dir", lambda: tmp_path)
    (tmp_path / "agenttalk.js").write_text("window.ParrotAgentTalk = {};")
    app = web.Application()
    assert serving.setup_agenttalk_sdk(app)
    # FILL IN: exercise GET/HEAD, startup auth exclusion and neighboring paths.
# FILL IN: missing asset, cache/revalidation, protected routes.

```

**Why** — Asset/public auth tests; implement the bounded scope and acceptance criteria above.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/server/ui/serving.py` — complete add independent mount function and relevant acceptance criteria.
- [ ] `packages/ai-parrot-server/tests/test_agenttalk_sdk_serving.py` — complete asset/public auth tests and relevant acceptance criteria.

## Acceptance Criteria

- [ ] AC6: exact GET/HEAD route serves only asset with proper headers, independent of admin UI.
- [ ] AC5: exclusion is deferred until startup and exact; denied protected endpoint remains denied.
- [ ] Missing SDK skips mount and logs a useful message.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_agenttalk_sdk_serving.py -q`

## Test Specification

Follow existing admin serving fixtures; use tmp_path asset, assert configured admin disabled and no index, check exact startup exclusion after auth setup, GET/HEAD, 404 neighboring URL, missing asset, MIME and cache headers including conditional request.

## Agent Instructions

1. Work in the feature worktree and read the complete spec.
2. Check dependency status, refresh verified contracts and anchors, update task status per SDD workflow.
3. Implement declared files only, complete every blueprint gap, run validation and record evidence in artifacts/logs.
4. Commit scoped changes and close with `parrot sdd task close TASK-6705 agenttalk-standalone-sdk verified`.

## Completion Note


- Task: TASK-6705
- Feature: agenttalk-standalone-sdk
- Implementation SHA: c27671646ab9fd951d9af9352816decb24931ad9
- Closed at (UTC): 2026-12-21T18:43:27+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 359.8s · Tokens: n/a |
