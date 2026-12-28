# TASK-6701: Sandbox served REPL report HTML

**Feature**: FEAT-1066 — REPL I/O gate and filesystem confinement
**Spec**: `sdd/specs/security-python-sanitizer-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b07c7571b417`

## Context

Implement M3: report response sandbox in the feature spec, for the linked major vulnerability reports. Claim actor: `agent:sdd-fix:bbabc821`.

## Scope

**Ladder**: R6 · reuses existing mechanisms in spec §3 (M3: report response sandbox)

Actual report HTML HTTP responses enforce an opaque-origin sandbox while allowing supported interactive chart scripts. No policy change for unrelated static routes.

Implement only this module and listed tests. Related modules have separate tasks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Register response preparation hook |
| `packages/ai-parrot-server/src/parrot/handlers/csp.py` | MODIFY | Build report-specific CSP and security headers |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | Static serving response regressions |

## Codebase Contract (Anti-Hallucination)

`packages/ai-parrot-server/src/parrot/manager/manager.py`: `_bind_repl_registry(self, app: web.Application) -> None` (:3213) binds the registry and appends middleware before freeze; `from aiohttp import web` already imported. `packages/ai-parrot-server/src/parrot/handlers/csp.py` builds CSP via `build_csp_headers(*, js_bundles: Iterable[object] = (), frame_ancestors: str = "'self'") -> Mapping[str, str]`. `app.on_response_prepare` is the appropriate existing aiohttp signal used by `server/ui/serving.py`. No existing report-specific policy. `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` imports `BotManager`, `web`, `pytest` and has a manager stub fixture.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/csp.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._bind_repl_registry",
    "sym:packages/ai-parrot-server/src/parrot/handlers/csp.py#build_csp_headers"
  ]
}
```

## Implementation Blueprint

1. In `packages/ai-parrot-server/src/parrot/handlers/csp.py`, anchor `def build_csp_headers(` (one occurrence). Add a typed report-specific CSP header builder, returning a Mapping, with opaque-origin `sandbox allow-scripts`, no allow-same-origin, restrictive directives listed in spec M3. Keep existing infographic CSP unchanged. Verify chart library origins from the actual supported renderers. Explain reverse proxy direct-serving requirement in helper docstring.
2. In `packages/ai-parrot-server/src/parrot/manager/manager.py`, anchor `app.middlewares.append(repl_session_end)` (one occurrence). Register an async on_response_prepare callback for decoded normalized `/static/reports/` paths and HTML responses, including conditional/range requests; add separate CSP header to preserve any existing policy. Keep unrelated routes untouched. This hook also runs for FileResponse and avoids a meta tag.
3. In `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`, anchor `def stub_bot_factory():` (one occurrence). Add aiohttp test app/static routes under tmp_path, invoke `_bind_repl_registry`, assert enforced policy on actual report HTML, conditional/range cases, path-prefix lookalikes, unrelated static assets and existing CSP. Confirm chart script policy has no same-origin escape.

### Fill in checklist

- [ ] Verify each anchor and signature against current worktree.
- [ ] Apply all listed edits and focused regression tests.
- [ ] Run validation and inspect actual side effects / response evidence.

## Acceptance Criteria

- [ ] Spec AC4: Actual report HTML HTTP responses enforce an opaque-origin sandbox while allowing supported interactive chart scripts. No policy change for unrelated static routes.
- [ ] Focused regression tests pass without unrelated behavior changes.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

## Completion Note

- Task: TASK-6701
- Feature: security-python-sanitizer-fixes-2
- Implementation SHA: 97d70547b31afef8ee823cf2eda46bdce621b119
- Closed at (UTC): 2026-12-20T16:00:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 124s · Tokens: 100825 total |
