# TASK-6716: Exact public auth SDK and non-secret config routes

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6709, TASK-6715
**Assigned-to**: unassigned

---

## Context

Implements module M4 of the approved specification. Exact public auth SDK and non-secret config routes contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M4 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Vite build, dist/* wheel data, startup helper verified: packages/ai-parrot-server/src/parrot/server/ui/serving.py:98. Does NOT Exist setup_auth_sdk (query: rg setup_auth_sdk packages/ai-parrot-server/src) · est. ~180 LOC for M4 total (task owns the subset below).

- Use _dist_dir and _register_auth_exclusions_on_startup existing helpers, exact GET/HEAD paths and fixed file only.
- Config response contains methods, public client profiles and loginBase, checks actual backend availability and OAUTH_UPSTREAM_IDP_BACKENDS.
- Serve independent of ENABLE_UI_ADMIN and index.html, no broad resource exclusions.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/server/ui/serving.py` | MODIFY | Add standalone asset/config mount independent of SPA |
| `packages/ai-parrot-server/tests/test_auth_sdk_serving.py` | CREATE | Public route and capability checks |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `from pathlib import Path` — `packages/ai-parrot-server/tests/test_auth_sdk_serving.py`; existing platform/dependency or repository import; recheck source on implementation.
- `import pytest` — `packages/ai-parrot-server/tests/test_auth_sdk_serving.py`; existing platform/dependency or repository import; recheck source on implementation.
- `from aiohttp import web` — `packages/ai-parrot-server/tests/test_auth_sdk_serving.py`; existing platform/dependency or repository import; recheck source on implementation.
- `from parrot.server.ui import serving` — `packages/ai-parrot-server/tests/test_auth_sdk_serving.py`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/server/ui/serving.py:51` — _dist_dir(). Verified line: `def _dist_dir() -> Path:`.
- `packages/ai-parrot-server/src/parrot/server/ui/serving.py:98` — _register_auth_exclusions_on_startup. Verified line: `async def _register_auth_exclusions_on_startup(app: web.Application, patterns: list[str]) -> None:`.
- `packages/ai-parrot-server/src/parrot/server/ui/serving.py:232` — setup_admin_ui. Verified line: `def setup_admin_ui(`.
- `packages/ai-parrot-server/tests/test_admin_ui_serving.py:235` — startup ordering fixture. Verified line: `async def test_survives_real_entrypoint_ordering(self, fake_dist, aiohttp_client):`.
- `packages/ai-parrot-server/src/parrot/server/ui/serving.py:232` — existing edit anchor `def setup_admin_ui(`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M4 remainder is absent on reviewed base: setup_auth_sdk (query: rg setup_auth_sdk packages/ai-parrot-server/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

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
      "path": "packages/ai-parrot-server/tests/test_auth_sdk_serving.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_dist_dir",
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_register_auth_exclusions_on_startup"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Use _dist_dir and _register_auth_exclusions_on_startup existing helpers, exact GET/HEAD paths and fixed file only. — this implements the bounded contract in §2 and M4.
2. Config response contains methods, public client profiles and loginBase, checks actual backend availability and OAUTH_UPSTREAM_IDP_BACKENDS. — this implements the bounded contract in §2 and M4.
3. Serve independent of ENABLE_UI_ADMIN and index.html, no broad resource exclusions. — this implements the bounded contract in §2 and M4.

### `packages/ai-parrot-server/src/parrot/server/ui/serving.py` (MODIFY)
Anchor: `def setup_admin_ui(` — `packages/ai-parrot-server/src/parrot/server/ui/serving.py:232`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```python
# from aiohttp import web; from navconfig import config (existing imports)
def setup_auth_sdk(app: web.Application) -> bool:
    """Register exact GET/HEAD SDK and public-config routes if packaged; no catch-all."""
    # FILL IN: fixed dist FileResponse and JSON config, register precise deferred auth exclusion
    raise NotImplementedError

async def _auth_sdk_config(request: web.Request) -> web.Response:
    """Publish allow-listed non-secret method/client config and check configured backends/routes."""
    # FILL IN: consult app auth backend map/named oauth routes and explicit config; no secrets
    raise NotImplementedError
```
**Why this shape**: Add standalone asset/config mount independent of SPA. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### `packages/ai-parrot-server/tests/test_auth_sdk_serving.py` (CREATE)
```python
from pathlib import Path
import pytest
from aiohttp import web
from parrot.server.ui import serving

@pytest.mark.asyncio
async def test_auth_sdk_asset_and_config(aiohttp_client, tmp_path, monkeypatch):
    # FILL IN: fixed fake dist asset and backend capability fixture; assert precise asset/config route, no-store and no secrets.
    raise NotImplementedError

# FILL IN: absent asset, disabled SPA, deferred exclusions, wrong methods/path and disabled Azure/ADFS tests.
```
**Why this shape**: Public route and capability checks. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/server/ui/serving.py` — complete add standalone asset/config mount independent of spa, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/tests/test_auth_sdk_serving.py` — complete public route and capability checks, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC6 exact routes, precise startup exclusions, missing asset behavior and separate SPA switch.
- [ ] AC7 nonsecret capability config validates enabled backends and secure profiles.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_auth_sdk_serving.py -q`

## Test Specification

- AC6 exact routes, precise startup exclusions, missing asset behavior and separate SPA switch.
- AC7 nonsecret capability config validates enabled backends and secure profiles.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6716
- Feature: standalone-html-auth-sdk
- Implementation SHA: 3ca4891f21c3e74d29b7dbc2112280a02760f0a0
- Closed at (UTC): 2026-12-21T23:32:01+00:00
- Fix commits: 6290b9461514f2e1510c1e66ee46f8a37119d73d

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| lint_residual | serving.py:611 ASYNC240 (bundle.is_file in async handler) left as reported debt |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
| validation_note | Task-tier receipt covers the delivered code (34 tests), before the review fix. Merge tier 54 passed; FAIL only for the two e2e scenarios TASK-6723 creates. |
