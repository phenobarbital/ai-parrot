# TASK-6723: Standalone example and required browser regression scenarios

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6717, TASK-6719, TASK-6722
**Assigned-to**: unassigned

---

## Context

Implements module M7 of the approved specification. Standalone example and required browser regression scenarios contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M7 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses User-saved example and AgentTalk route verified: packages/ai-parrot-server/src/parrot/manager/manager.py:2905; browser fixtures. Does NOT Exist standalone_auth.html (query: rg --files examples -g standalone_auth.html) · est. ~100 LOC for M7 total (task owns the subset below).

- Create copyable reference with no hardcoded TROC defaults, safe rendering and configurable agent.
- Build actual bundle and native SPA; owned browser and controlled HTTP fake auth/SSO/AgentTalk, no real LLM or network.
- Implement exact frozen E2E node IDs from plan; cover standalone local and embedded, native C1/C2 and denied access. Run task tests with PARROT_TEST_E2E=1; do not treat opt-in skips as passed evidence. Live provider validation documented separately, user baseline confirmed.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `examples/standalone_auth.html` | CREATE | Copyable HTML using single SDK, C1/C2 and AgentTalk |
| `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py` | CREATE | Freeze deterministic nodes for both E2E scenarios |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `from __future__ import annotations` — `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py`; existing platform/dependency or repository import; recheck source on implementation.
- `import pytest` — `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py`; existing platform/dependency or repository import; recheck source on implementation.
- `from parrot.e2e.errors import E2EPrerequisiteError` — `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py`; existing platform/dependency or repository import; recheck source on implementation.
- `from parrot.e2e.models import TargetConfig` — `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py`; existing platform/dependency or repository import; recheck source on implementation.
- `from parrot.e2e.targets.browser import build_browser_adapter` — `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py`; existing platform/dependency or repository import; recheck source on implementation.

### Existing Signatures to Use

- `packages/ai-parrot-server/tests/e2e/test_ui.py:79` — existing owned browser E2E pattern. Verified line: `async def test_ui_browser_console_network(e2e_supervisor_factory) -> None:`.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:2905` — AgentTalk route. Verified line: `router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)`.
- `examples/auth_ui/verizon_visits_executive_narrative.html:1024` — user's baseline, untracked read-only. Verified line: `const creds = await TrocAuth.ready();`.

### Does NOT Exist

- The M7 remainder is absent on reviewed base: standalone_auth.html (query: rg --files examples -g standalone_auth.html)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "examples/standalone_auth.html",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/e2e/test_auth_sdk.py",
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
1. Create copyable reference with no hardcoded TROC defaults, safe rendering and configurable agent. — this implements the bounded contract in §2 and M7.
2. Build actual bundle and native SPA; owned browser and controlled HTTP fake auth/SSO/AgentTalk, no real LLM or network. — this implements the bounded contract in §2 and M7.
3. Implement exact frozen E2E node IDs from plan; cover standalone local and embedded, native C1/C2 and denied access. Run task tests with PARROT_TEST_E2E=1; do not treat opt-in skips as passed evidence. Live provider validation documented separately, user baseline confirmed. — this implements the bounded contract in §2 and M7.

### `examples/standalone_auth.html` (CREATE)
```html
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>AI-Parrot authentication example</title></head>
<body>
  <label for="question">Question</label><input id="question"><button id="send">Ask</button><button id="signout">Sign out</button>
  <pre id="result" aria-live="polite"></pre>
  <!-- FILL IN: documented script src and configurable api/auth/agent values; no secret values.
       Use ParrotAuth.ready/agent/signOut and safe textContent, show credential-free status. Demonstrate iframe use. -->
</body></html>
```
**Why this shape**: Copyable HTML using single SDK, C1/C2 and AgentTalk. Preserve the exact contract in §2 and M7; implement only the marked logic and its tests.

### `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py` (CREATE)
```python
from __future__ import annotations
import pytest
from parrot.e2e.errors import E2EPrerequisiteError
from parrot.e2e.models import TargetConfig
from parrot.e2e.targets.browser import build_browser_adapter
# FILL IN: existing e2e_supervisor_factory, owned browser and local fixture HTTP app with contract-level auth/consent, SSE and policy denial.
# Missing browser/build prerequisites raise typed BLOCKED, no silent skip or external requests.
@pytest.mark.asyncio
async def test_auth_sdk_local_and_embedded(e2e_supervisor_factory):
    """Real built SDK in file:// and frame: C1 MFA, C2 generic and simulated ADFS/Azure callbacks, AgentTalk and denial."""
    raise NotImplementedError

@pytest.mark.asyncio
async def test_auth_sdk_native_login(e2e_supervisor_factory):
    """Real native login against fixture: challenge, device initiation/approval, safe redirects, renewal and policy checks."""
    raise NotImplementedError
```
**Why this shape**: Freeze deterministic nodes for both E2E scenarios. Preserve the exact contract in §2 and M7; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `examples/standalone_auth.html` — complete copyable html using single sdk, c1/c2 and agenttalk, bounded by the criteria below; verify fresh anchors.
- [ ] `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py` — complete freeze deterministic nodes for both e2e scenarios, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC3/AC12 deterministic required scenarios pass after implementation, verify no leaks or unsafe redirects.
- [ ] AC7 example usable with configured server and script.
- [ ] AC6 actual public SDK route exercised via integration.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `PARROT_TEST_E2E=1 pytest packages/ai-parrot-server/tests/e2e/test_auth_sdk.py::test_auth_sdk_local_and_embedded packages/ai-parrot-server/tests/e2e/test_auth_sdk.py::test_auth_sdk_native_login -q`

## Test Specification

- AC3/AC12 deterministic required scenarios pass after implementation, verify no leaks or unsafe redirects.
- AC7 example usable with configured server and script.
- AC6 actual public SDK route exercised via integration.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6723
- Feature: standalone-html-auth-sdk
- Implementation SHA: 10dcb2bc6e80acc9b35a213111c4cbc0e0c480cf
- Closed at (UTC): 2026-12-22T00:56:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| behaviour_note | Embedded scenario uses a test-launched Chromium, not Obscura (no iframe child frames). Azure and ADFS are simulated; token renewal and passkeys are not covered. |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 2542s · Tokens: n/a |
| validation_note | Merge tier green (57 passed; the 2 e2e nodes skip there, opt-in). Run separately with PARROT_TEST_E2E=1 on the merged branch: e2e plus serving 40 passed, no skips. |
